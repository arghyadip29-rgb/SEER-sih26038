function metrics = train_dr_classifier(aptosDir, saveDir, opts)
% TRAIN_DR_CLASSIFIER  ResNet-50 transfer learning on APTOS 2019 (grades 0-4).
%
%   train_dr_classifier('data/aptos2019', 'models/dr_classifier/model_v1')
%
% aptosDir must hold train.csv (id_code,diagnosis) and train_images/*.png.
% Requires R2024a+, Deep Learning, Image Processing and Statistics toolboxes,
% and the "Deep Learning Toolbox Model for ResNet-50 Network" add-on.
% Split is 70/15/15, stratified, fixed seed. The referral threshold is chosen
% on the validation split; the test split is scored once.

    arguments
        aptosDir (1,:) char
        saveDir  (1,:) char
        opts.MaxEpochs (1,1) double = 20
        opts.MiniBatchSize (1,1) double = 32
        opts.LearnRate (1,1) double = 1e-4
        opts.MaxImages (1,1) double = Inf   % small value for a smoke run
    end

    root = fileparts(fileparts(mfilename('fullpath')));
    addpath(genpath(root));
    rng(42);
    inputSize = [224 224 3];
    classes = ["0" "1" "2" "3" "4"];

    T = readtable(fullfile(aptosDir, 'train.csv'), 'TextType', 'string');
    if isfinite(opts.MaxImages)
        T = T(randperm(height(T), min(opts.MaxImages, height(T))), :);
    end

    % Preprocess once and cache
    cacheDir = fullfile(aptosDir, 'preprocessed_224');
    if ~isfolder(cacheDir), mkdir(cacheDir); end
    files = strings(height(T), 1);
    for i = 1:height(T)
        files(i) = fullfile(cacheDir, T.id_code(i) + ".png");
        if ~isfile(files(i))
            img = preprocess_fundus(char(fullfile(aptosDir, 'train_images', T.id_code(i) + ".png")), inputSize(1:2));
            imwrite(im2uint8(img), files(i));
        end
        if mod(i, 200) == 0, fprintf('preprocessed %d / %d\n', i, height(T)); end
    end

    % Stratified 70/15/15 split
    split = strings(height(T), 1);
    for g = 0:4
        k = find(T.diagnosis == g);
        k = k(randperm(numel(k)));
        nTrain = round(0.70 * numel(k));
        nVal = round(0.15 * numel(k));
        split(k(1:nTrain)) = "train";
        split(k(nTrain+1:nTrain+nVal)) = "val";
        split(k(nTrain+nVal+1:end)) = "test";
    end
    labels = categorical(string(T.diagnosis), classes);

    augmenter = imageDataAugmenter('RandXReflection', true, 'RandYReflection', true, ...
        'RandRotation', [-180 180], 'RandScale', [0.85 1.15]);
    makeDs = @(k, varargin) augmentedImageDatastore(inputSize(1:2), ...
        imageDatastore(cellstr(files(k)), 'Labels', labels(k)), varargin{:});
    dsTrain = makeDs(split == "train", 'DataAugmentation', augmenter);
    dsVal = makeDs(split == "val");
    dsTest = makeDs(split == "test");

    % Inverse-frequency class weights (APTOS is mostly grade 0)
    counts = countcats(labels(split == "train"));
    weights = (sum(counts) ./ (numel(classes) * max(counts, 1)))';
    lossFcn = @(Y, targets) crossentropy(Y, targets, weights, WeightsFormat="C", NormalizationFactor="batch-size");

    net = imagePretrainedNetwork("resnet50", NumClasses=numel(classes));
    trainOpts = trainingOptions('adam', ...
        'InitialLearnRate', opts.LearnRate, 'MaxEpochs', opts.MaxEpochs, ...
        'MiniBatchSize', opts.MiniBatchSize, 'L2Regularization', 1e-3, ...
        'Shuffle', 'every-epoch', 'ValidationData', dsVal, ...
        'ValidationFrequency', max(1, floor(nnz(split == "train") / opts.MiniBatchSize)), ...
        'ValidationPatience', 5, 'OutputNetwork', 'best-validation', ...
        'Metrics', 'accuracy', 'Verbose', true);
    net = trainnet(dsTrain, net, lossFcn, trainOpts);

    % Threshold: highest one that still gives >= 92% sensitivity on validation
    valScores = minibatchpredict(net, dsVal);
    valRef = T.diagnosis(split == "val") >= 2;
    refScore = sum(valScores(:, 3:5), 2);
    positives = sort(refScore(valRef), 'descend');
    threshold = double(positives(ceil(0.92 * numel(positives))));

    metrics = evaluate_model(T.diagnosis(split == "test"), minibatchpredict(net, dsTest), threshold);
    metrics.dataset = 'APTOS 2019 held-out test split';
    metrics.n_train = nnz(split == "train");
    metrics.n_val = nnz(split == "val");
    metrics.smoke_run = isfinite(opts.MaxImages);
    metrics.timestamp = char(datetime('now', 'Format', 'yyyy-MM-dd HH:mm:ss'));

    if ~isfolder(saveDir), mkdir(saveDir); end
    modelVersion = ['seer-resnet50-' char(datetime('now', 'Format', 'yyyyMMdd-HHmm'))];
    save(fullfile(saveDir, 'model.mat'), 'net', 'threshold', 'inputSize', 'modelVersion');
    writetable(table(T.id_code, T.diagnosis, split, 'VariableNames', {'id_code', 'diagnosis', 'split'}), ...
        fullfile(saveDir, 'split.csv'));
    metrics.model_version = modelVersion;
    write_json(fullfile(saveDir, 'metrics.json'), metrics);
    fprintf('Saved model and metrics to %s\n', saveDir);
end
