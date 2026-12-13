function result = predict_dr(modelPath, imgPath, gradcamPath)
% PREDICT_DR  DR grading with a trained network. No model, no result.
%
% Requires: Deep Learning Toolbox, Image Processing Toolbox
%
% Inputs:
%   modelPath   - .mat file written by train_dr_classifier
%   imgPath     - fundus photograph
%   gradcamPath - PNG file to write the Grad-CAM overlay to

    if ~isfile(modelPath)
        error('seer:noModel', 'No trained model at %s. Run train_dr_classifier first.', modelPath);
    end
    M = load(modelPath, 'net', 'threshold', 'inputSize', 'modelVersion');

    [img, mask, quality] = preprocess_fundus(imgPath, M.inputSize(1:2));
    X = single(im2uint8(img));          % same scaling as training

    probs = double(gather(extractdata(predict(M.net, dlarray(X, 'SSCB')))));
    probs = probs(:)';
    [maxProb, idx] = max(probs);
    grade = idx - 1;
    referableProb = sum(probs(3:5));
    referable = referableProb >= M.threshold;

    % Grad-CAM for the predicted class, from the network's own gradients
    cam = rescale(gradCAM(M.net, X, idx));
    heat = ind2rgb(uint8(cam * 255), jet(256));
    imwrite(0.55 * im2double(img) + 0.45 * heat, gradcamPath);

    urgency = { 'Routine recall (12 months)'
                'Re-screen in 6-12 months'
                'Priority Referral (within 4-6 weeks)'
                'Urgent Referral (within 1-2 weeks)'
                'Emergency Immediate Evaluation (same-day)' };
    if referable && grade < 2
        advice = 'Refer for review (referable probability above screening threshold)';
    else
        advice = urgency{idx};
    end

    result = struct( ...
        'grade', grade, ...
        'referable_dr', referable, ...
        'referable_probability', referableProb, ...
        'decision_threshold', M.threshold, ...
        'probabilities', probs, ...
        'confidence', round(maxProb * 100, 2), ...
        'quality', quality, ...
        'urgency', advice, ...
        'lesion_analysis', analyze_lesions(img, mask), ...
        'model_version', M.modelVersion);
end
