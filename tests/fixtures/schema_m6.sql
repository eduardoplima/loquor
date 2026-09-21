CREATE TABLE IF NOT EXISTS sessions (
    id INTEGER PRIMARY KEY,
    mode TEXT NOT NULL CHECK (mode IN ('read_aloud', 'spontaneous')),
    pause_threshold_ms INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    config_snapshot TEXT,
    text_id INTEGER REFERENCES texts(id),
    prompt_id INTEGER REFERENCES prompts(id),
    CHECK (text_id IS NULL OR mode = 'read_aloud'),
    CHECK (prompt_id IS NULL OR mode = 'spontaneous')
);

CREATE TABLE IF NOT EXISTS recordings (
    id INTEGER PRIMARY KEY,
    session_id INTEGER NOT NULL REFERENCES sessions(id),
    wav_path TEXT NOT NULL,
    sample_rate INTEGER NOT NULL,
    duration_ms INTEGER NOT NULL,
    capture_meta TEXT
);

CREATE TABLE IF NOT EXISTS intervals (
    id INTEGER PRIMARY KEY,
    recording_id INTEGER NOT NULL REFERENCES recordings(id),
    kind TEXT NOT NULL CHECK (kind IN ('speech', 'silence')),
    start_ms INTEGER NOT NULL,
    end_ms INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_intervals_recording ON intervals(recording_id);

CREATE TABLE IF NOT EXISTS syllable_nuclei (
    id INTEGER PRIMARY KEY,
    recording_id INTEGER NOT NULL REFERENCES recordings(id),
    time_ms INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_nuclei_recording ON syllable_nuclei(recording_id);

CREATE TABLE IF NOT EXISTS reading_words (
    id INTEGER PRIMARY KEY,
    recording_id INTEGER NOT NULL REFERENCES recordings(id),
    position INTEGER NOT NULL,
    op TEXT NOT NULL CHECK (op IN ('match', 'substitute', 'skip', 'insert')),
    ref_index INTEGER,
    ref_word TEXT,
    spoken_word TEXT,
    start_ms INTEGER,
    end_ms INTEGER,
    confidence REAL
);
CREATE INDEX IF NOT EXISTS idx_reading_words_recording ON reading_words(recording_id);

CREATE TABLE IF NOT EXISTS texts (
    id INTEGER PRIMARY KEY,
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    difficulty TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS prompts (
    id INTEGER PRIMARY KEY,
    title TEXT NOT NULL,
    body TEXT NOT NULL,
    difficulty TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS transcript_words (
    id INTEGER PRIMARY KEY,
    recording_id INTEGER NOT NULL REFERENCES recordings(id),
    position INTEGER NOT NULL,
    word TEXT NOT NULL,
    start_ms INTEGER,
    end_ms INTEGER,
    syllables INTEGER NOT NULL,
    syllable_method TEXT NOT NULL CHECK (syllable_method IN ('cmudict', 'rule', 'none')),
    punct_label TEXT NOT NULL DEFAULT '0',
    is_clause_start INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_transcript_words_recording ON transcript_words(recording_id);
