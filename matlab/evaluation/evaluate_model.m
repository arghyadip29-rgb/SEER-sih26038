function r = evaluate_model(yTrue, scores, threshold)
% EVALUATE_MODEL  Referable-DR (grade >= 2) and 5-grade metrics.
%   yTrue  - true grades 0..4;  scores - N x 5 class probabilities
% Requires: Statistics and Machine Learning Toolbox

    yTrue = double(yTrue(:));
    scores = double(scores);
    truth = yTrue >= 2;
    refScore = sum(scores(:, 3:5), 2);
    pred = refScore >= threshold;

    TP = sum(pred & truth);   FN = sum(~pred & truth);
    TN = sum(~pred & ~truth); FP = sum(pred & ~truth);
    [~, idx] = max(scores, [], 2);
    grades = idx - 1;
    C = confusionmat(yTrue, grades, 'Order', 0:4);

    % Quadratic weighted kappa
    [i, j] = meshgrid(0:4, 0:4);
    W = (i - j).^2 / 16;
    E = sum(C, 2) * sum(C, 1) / sum(C(:));
    kappa = 1 - sum(W(:) .* C(:)) / sum(W(:) .* E(:));

    [~, ~, ~, auc] = perfcurve(truth, refScore, true);

    r = struct('n', numel(yTrue), 'threshold', threshold, ...
        'TP', TP, 'TN', TN, 'FP', FP, 'FN', FN, ...
        'referable_sensitivity', 100 * TP / max(1, TP + FN), ...
        'sensitivity_ci95', wilson(TP, TP + FN), ...
        'referable_specificity', 100 * TN / max(1, TN + FP), ...
        'specificity_ci95', wilson(TN, TN + FP), ...
        'referable_accuracy', 100 * (TP + TN) / numel(yTrue), ...
        'precision', 100 * TP / max(1, TP + FP), ...
        'roc_auc', auc, ...
        'five_grade_accuracy', 100 * mean(grades == yTrue), ...
        'quadratic_weighted_kappa', kappa, ...
        'confusion_matrix', C);

    fprintf('n=%d  sensitivity %.2f%%  specificity %.2f%%  AUC %.3f  5-grade acc %.2f%%  QWK %.3f\n', ...
        r.n, r.referable_sensitivity, r.referable_specificity, auc, r.five_grade_accuracy, kappa);
end

function ci = wilson(k, n)
% 95% Wilson score interval, in percent
    if n == 0, ci = [0 100]; return; end
    z = 1.959964; p = k / n;
    centre = p + z^2 / (2 * n);
    half = z * sqrt(p * (1 - p) / n + z^2 / (4 * n^2));
    ci = 100 * [centre - half, centre + half] / (1 + z^2 / n);
end
