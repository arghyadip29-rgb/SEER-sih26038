function run_inference(jobPath)
% RUN_INFERENCE  Entry point for the Node server: read a job file, write JSON.
    job = jsondecode(fileread(jobPath));
    result = predict_dr(job.model_path, job.image_path, job.gradcam_path);
    fid = fopen(job.output_path, 'w');
    assert(fid > 0, 'seer:io', 'Cannot write %s', job.output_path);
    closer = onCleanup(@() fclose(fid));
    fwrite(fid, jsonencode(result), 'char');
end
