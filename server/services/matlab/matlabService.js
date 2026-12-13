// Bridge to MATLAB. If MATLAB or the trained model is missing, analysis fails.
// There is no stand-in grader.
import { existsSync, mkdirSync, writeFileSync, readFileSync, rmSync } from 'fs';
import { join, dirname, resolve } from 'path';
import { fileURLToPath } from 'url';
import { execFile } from 'child_process';
import crypto from 'crypto';

const here = dirname(fileURLToPath(import.meta.url));
const SERVER_ROOT = join(here, '..', '..');
const REPO_ROOT = join(SERVER_ROOT, '..');
const UPLOAD_DIR = join(SERVER_ROOT, 'uploads');
const GRADCAM_DIR = join(UPLOAD_DIR, 'gradcam');
mkdirSync(GRADCAM_DIR, { recursive: true });

export const MODEL_DIR = join(REPO_ROOT, 'models', 'dr_classifier', 'model_v1');

const CATEGORIES = [
  'No Apparent DR',
  'Mild Non-Proliferative DR (Mild NPDR)',
  'Moderate Non-Proliferative DR (Moderate NPDR)',
  'Severe Non-Proliferative DR (Severe NPDR)',
  'Proliferative Diabetic Retinopathy (PDR)',
];

export class MatlabUnavailableError extends Error {}

const imageExtension = (buf) => {
  if (buf.length > 3 && buf[0] === 0xff && buf[1] === 0xd8) return '.jpg';
  if (buf.length > 8 && buf.readUInt32BE(0) === 0x89504e47) return '.png';
  return null;
};

// MATLAB single-quoted string literal
const quote = (s) => `'${String(s).replace(/'/g, "''")}'`;

export class MatlabService {
  get matlabPath() { return process.env.MATLAB_PATH || null; }

  get modelPath() { return resolve(process.env.MODEL_FILE || join(MODEL_DIR, 'model.mat')); }

  problem() {
    if (!this.matlabPath || !existsSync(this.matlabPath)) return 'MATLAB_PATH is not set to a MATLAB executable';
    if (!existsSync(this.modelPath)) return `no trained model at ${this.modelPath}`;
    return null;
  }

  getStatus() {
    const problem = this.problem();
    return { status: problem ? 'unavailable' : 'ready', problem, matlabPath: this.matlabPath };
  }

  async analyzeFundus({ imageBuffer }) {
    const t0 = Date.now();
    const ext = imageBuffer ? imageExtension(imageBuffer) : null;
    if (!ext) throw new TypeError('A JPG or PNG fundus photograph is required');
    const problem = this.problem();
    if (problem) throw new MatlabUnavailableError(problem);

    // Stored name comes from the content hash only, never from the client
    const hash = crypto.createHash('sha256').update(imageBuffer).digest('hex').slice(0, 16);
    const saveName = `${hash}${ext}`;
    const imagePath = join(UPLOAD_DIR, saveName);
    writeFileSync(imagePath, imageBuffer);

    const runId = `${hash}_${crypto.randomUUID()}`;
    const jobPath = join(UPLOAD_DIR, `${runId}.job.json`);
    const outPath = join(UPLOAD_DIR, `${runId}.out.json`);
    const gradcamName = `gradcam_${hash}.png`;
    writeFileSync(jobPath, JSON.stringify({
      model_path: this.modelPath,
      image_path: imagePath,
      gradcam_path: join(GRADCAM_DIR, gradcamName),
      output_path: outPath,
    }));

    try {
      await this._run(`addpath(genpath(${quote(join(REPO_ROOT, 'matlab'))})); run_inference(${quote(jobPath)})`);
      const r = JSON.parse(readFileSync(outPath, 'utf8'));
      return {
        ...r,
        sharpness: r.quality >= 65 ? 'Gradable' : 'Below gradable threshold',
        image_path: `/uploads/${saveName}`,
        gradcam_path: `/uploads/gradcam/${gradcamName}`,
        icdr_mapping: {
          predicted_grade: r.grade,
          icdr_category: CATEGORIES[r.grade],
          why_this_grade: `Assigned by the image classifier with ${r.confidence}% softmax probability. It does not count individual lesions; confirm by examination.`,
          clinical_disclaimer: 'AI screening support. Final diagnosis requires slit-lamp biomicroscopy by an ophthalmologist.',
        },
        execution_mode: 'matlab',
        latency_ms: Date.now() - t0,
      };
    } finally {
      rmSync(jobPath, { force: true });
      rmSync(outPath, { force: true });
    }
  }

  _run(code) {
    const timeout = Number(process.env.MATLAB_TIMEOUT_MS || 180000);
    return new Promise((ok, fail) => {
      execFile(this.matlabPath, ['-batch', code], { timeout, windowsHide: true }, (err, stdout, stderr) => {
        if (err) fail(new Error(`MATLAB run failed: ${(stderr || stdout || err.message).trim().slice(-600)}`));
        else ok();
      });
    });
  }
}

export const matlabService = new MatlabService();
