-- ClearSAR database schema (PostgreSQL). Reference copy: the API creates these
-- tables automatically on startup from app/models.py.

CREATE TABLE IF NOT EXISTS users (
    id              SERIAL PRIMARY KEY,
    email           VARCHAR(255) NOT NULL UNIQUE,
    password_hash   VARCHAR(255) NOT NULL,          -- pbkdf2_sha256$iter$salt$hash
    full_name       VARCHAR(120),
    role            VARCHAR(20)  NOT NULL DEFAULT 'analyst',   -- admin | analyst
    is_active       BOOLEAN      NOT NULL DEFAULT TRUE,
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT now(),
    last_login_at   TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS jobs (
    id              VARCHAR(32)  PRIMARY KEY,
    user_id         INTEGER REFERENCES users(id) ON DELETE SET NULL,
    filename        VARCHAR(255) NOT NULL,
    file_size       INTEGER,
    season          VARCHAR(20)  NOT NULL DEFAULT 'summer',
    terrain         VARCHAR(20)  NOT NULL DEFAULT 'temperate',
    purpose         VARCHAR(20)  NOT NULL DEFAULT 'general',
    status          VARCHAR(20)  NOT NULL DEFAULT 'queued',    -- queued | running | completed | failed
    stage           VARCHAR(20)  NOT NULL DEFAULT 'ingest',    -- ingest | encode | denoise | decode | done
    progress        DOUBLE PRECISION NOT NULL DEFAULT 0,
    error           TEXT,
    attempts        INTEGER      NOT NULL DEFAULT 0,          -- UC-03 retries
    sar_key         VARCHAR(512),                   -- storage key of the grayscale SAR input
    optical_key     VARCHAR(512),                   -- storage key of the generated optical image
    model_name      VARCHAR(120),
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT now(),
    started_at      TIMESTAMPTZ,
    completed_at    TIMESTAMPTZ,
    elapsed_s       DOUBLE PRECISION
);
CREATE INDEX IF NOT EXISTS ix_jobs_user_id        ON jobs (user_id);
CREATE INDEX IF NOT EXISTS ix_jobs_status         ON jobs (status);
CREATE INDEX IF NOT EXISTS ix_jobs_created_at     ON jobs (created_at);
CREATE INDEX IF NOT EXISTS ix_jobs_status_created ON jobs (status, created_at);

CREATE TABLE IF NOT EXISTS scene_descriptions (
    id              SERIAL PRIMARY KEY,
    job_id          VARCHAR(32) NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    purpose         VARCHAR(20) NOT NULL DEFAULT 'general',    -- general | defense | flood
    status          VARCHAR(20) NOT NULL DEFAULT 'pending',    -- pending | running | completed | failed
    engine          VARCHAR(20),                                -- vlm | facts
    vlm_model       VARCHAR(120),
    text            TEXT,
    payload         JSON,                                       -- sections, confidence, sar_facts, ...
    error           TEXT,
    elapsed_s       DOUBLE PRECISION,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS ix_scene_descriptions_job_id ON scene_descriptions (job_id);

-- UC-09 Manage Dataset
CREATE TABLE IF NOT EXISTS datasets (
    id              SERIAL PRIMARY KEY,
    name            VARCHAR(120) NOT NULL,
    description     TEXT,
    source          VARCHAR(120) NOT NULL DEFAULT 'upload',   -- e.g. SEN12MS
    split           VARCHAR(20)  NOT NULL DEFAULT 'test',     -- train | val | test
    status          VARCHAR(20)  NOT NULL DEFAULT 'processing', -- processing | ready | invalid
    num_pairs       INTEGER      NOT NULL DEFAULT 0,
    skipped         INTEGER      NOT NULL DEFAULT 0,
    size_bytes      INTEGER      NOT NULL DEFAULT 0,
    storage_path    VARCHAR(512),
    report          JSON,                                      -- validation notes
    error           TEXT,
    uploaded_by     INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT now(),
    updated_at      TIMESTAMPTZ  NOT NULL DEFAULT now()
);

-- UC-08 Evaluate Model
CREATE TABLE IF NOT EXISTS evaluation_runs (
    id              SERIAL PRIMARY KEY,
    dataset_id      INTEGER REFERENCES datasets(id) ON DELETE SET NULL,
    model_name      VARCHAR(120) NOT NULL,
    inference_mode  VARCHAR(20)  NOT NULL,
    status          VARCHAR(20)  NOT NULL DEFAULT 'queued',   -- queued | running | completed | failed
    num_samples     INTEGER      NOT NULL DEFAULT 0,
    done_samples    INTEGER      NOT NULL DEFAULT 0,
    psnr            DOUBLE PRECISION,
    ssim            DOUBLE PRECISION,
    psnr_std        DOUBLE PRECISION,
    ssim_std        DOUBLE PRECISION,
    avg_inference_s DOUBLE PRECISION,
    samples         JSON,                                      -- [{name, psnr, ssim, seconds}]
    error           TEXT,
    started_by      INTEGER REFERENCES users(id) ON DELETE SET NULL,
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT now(),
    completed_at    TIMESTAMPTZ,
    elapsed_s       DOUBLE PRECISION
);
CREATE INDEX IF NOT EXISTS ix_evaluation_runs_dataset_id ON evaluation_runs (dataset_id);

CREATE TABLE IF NOT EXISTS baseline_models (
    id              SERIAL PRIMARY KEY,
    name            VARCHAR(120) NOT NULL,
    kind            VARCHAR(40)  NOT NULL DEFAULT 'GAN',      -- GAN | diffusion | other
    psnr            DOUBLE PRECISION,
    ssim            DOUBLE PRECISION,
    lpips           DOUBLE PRECISION,
    fid             DOUBLE PRECISION,
    notes           TEXT,
    source_url      VARCHAR(512),
    created_at      TIMESTAMPTZ  NOT NULL DEFAULT now()
);
