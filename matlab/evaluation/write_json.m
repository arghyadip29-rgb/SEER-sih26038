function write_json(path, data)
    fid = fopen(path, 'w');
    assert(fid > 0, 'seer:io', 'Cannot write %s', path);
    closer = onCleanup(@() fclose(fid));
    fwrite(fid, jsonencode(data, 'PrettyPrint', true), 'char');
end
