function metrics = evaluate_external(messidorDir, modelDir)
% EVALUATE_EXTERNAL  Score the trained model on Messidor-2, no retuning.
%
% messidorDir: images/ plus messidor_data.csv with columns
%   image_id, adjudicated_dr_grade, adjudicated_gradable

    addpath(genpath(fileparts(fileparts(mfilename('fullpath')))));
    M = load(fullfile(modelDir, 'model.mat'));
    T = readtable(fullfile(messidorDir, 'messidor_data.csv'), 'TextType', 'string');
    T = T(T.adjudicated_gradable == 1 & ~isnan(T.adjudicated_dr_grade), :);

    scores = zeros(height(T), 5);
    for i = 1:height(T)
        img = preprocess_fundus(char(fullfile(messidorDir, 'images', T.image_id(i))), M.inputSize(1:2));
        X = single(im2uint8(img));
        p = gather(extractdata(predict(M.net, dlarray(X, 'SSCB'))));
        scores(i, :) = p(:)';
        if mod(i, 200) == 0, fprintf('scored %d / %d\n', i, height(T)); end
    end

    metrics = evaluate_model(T.adjudicated_dr_grade, scores, M.threshold);
    metrics.dataset = 'Messidor-2 external validation (gradable images)';
    metrics.model_version = M.modelVersion;
    write_json(fullfile(modelDir, 'metrics_messidor2.json'), metrics);
end
