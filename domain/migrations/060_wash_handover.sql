CREATE TABLE wash_handover_sheets (
    sheet TEXT PRIMARY KEY CHECK(length(sheet) BETWEEN 1 AND 160),
    shift TEXT NOT NULL CHECK(length(shift) BETWEEN 1 AND 80),
    stage TEXT NOT NULL CHECK(length(stage) BETWEEN 1 AND 80),
    on_date TEXT NOT NULL CHECK(length(on_date) BETWEEN 1 AND 10),
    crews TEXT NOT NULL CHECK(length(crews) BETWEEN 3 AND 200),
    source TEXT NOT NULL CHECK(length(source) BETWEEN 1 AND 80),
    signed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    digest TEXT NOT NULL,
    key_waits INTEGER NOT NULL CHECK(key_waits >= 0),
    changeovers INTEGER NOT NULL CHECK(changeovers >= 0),
    item_count INTEGER NOT NULL CHECK(item_count >= 0),
    cabinet_list TEXT NOT NULL
);
CREATE INDEX wash_handover_by_day ON wash_handover_sheets (on_date, stage, shift);

CREATE TABLE wash_handover_items (
    sheet TEXT NOT NULL REFERENCES wash_handover_sheets(sheet),
    position INTEGER NOT NULL CHECK(position >= 1),
    garment TEXT NOT NULL CHECK(length(garment) BETWEEN 1 AND 80),
    garment_revision INTEGER NOT NULL CHECK(garment_revision > 0),
    check_ref TEXT NOT NULL CHECK(length(check_ref) BETWEEN 1 AND 80),
    check_revision INTEGER NOT NULL CHECK(check_revision > 0),
    inspection TEXT NOT NULL,
    cabinet TEXT NOT NULL,
    method TEXT NOT NULL CHECK(method IN ('standard', 'isolate-solvent')),
    isolate INTEGER NOT NULL CHECK(isolate IN (0, 1)),
    crew TEXT NOT NULL CHECK(length(crew) BETWEEN 1 AND 80),
    PRIMARY KEY(sheet, position),
    UNIQUE(sheet, garment)
);
CREATE INDEX wash_handover_items_crew ON wash_handover_items (crew, check_ref);
