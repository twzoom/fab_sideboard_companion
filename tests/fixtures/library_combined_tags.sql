BEGIN TRANSACTION;
CREATE TABLE ackfingerprintrow (
	id INTEGER NOT NULL, 
	matchup_id INTEGER NOT NULL, 
	fingerprint VARCHAR NOT NULL, 
	CONSTRAINT pk_ackfingerprintrow PRIMARY KEY (id), 
	CONSTRAINT fk_ackfingerprintrow_matchup_id_matchuprow FOREIGN KEY(matchup_id) REFERENCES matchuprow (id) ON DELETE CASCADE, 
	CONSTRAINT uq_ackfingerprintrow_key UNIQUE (matchup_id, fingerprint)
);
CREATE TABLE alembic_version (
	version_num VARCHAR(32) NOT NULL, 
	CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num)
);
INSERT INTO "alembic_version" VALUES('0023');
CREATE TABLE appsetting (
	name VARCHAR NOT NULL, 
	value VARCHAR NOT NULL, 
	CONSTRAINT pk_appsetting PRIMARY KEY (name)
);
CREATE TABLE combinedtagrow (
	id INTEGER NOT NULL, 
	deck_id INTEGER NOT NULL, 
	tag VARCHAR NOT NULL, 
	formula_json TEXT NOT NULL, 
	CONSTRAINT pk_combinedtagrow PRIMARY KEY (id), 
	CONSTRAINT uq_combinedtagrow_key UNIQUE (deck_id, tag), 
	CONSTRAINT fk_combinedtagrow_deck_id_deck FOREIGN KEY(deck_id) REFERENCES deck (id) ON DELETE CASCADE
);
CREATE TABLE corecardrow (
	id INTEGER NOT NULL, 
	deck_id INTEGER NOT NULL, 
	name VARCHAR NOT NULL, 
	pitch INTEGER NOT NULL, 
	CONSTRAINT pk_corecardrow PRIMARY KEY (id), 
	CONSTRAINT ck_corecardrow_pitch CHECK (pitch BETWEEN 0 AND 4), 
	CONSTRAINT fk_corecardrow_deck_id_deck FOREIGN KEY(deck_id) REFERENCES deck (id) ON DELETE CASCADE, 
	CONSTRAINT uq_corecardrow_key UNIQUE (deck_id, name, pitch)
);
CREATE TABLE "deck" (
	id INTEGER NOT NULL PRIMARY KEY AUTOINCREMENT, 
	fabrary_link VARCHAR, 
	name VARCHAR NOT NULL, 
	format VARCHAR(16) NOT NULL, 
	hero_name VARCHAR NOT NULL, 
	hero_pitch INTEGER NOT NULL, 
	turn_order_default VARCHAR(16) NOT NULL, 
	default_loadout_choice JSON, 
	card_db_version VARCHAR NOT NULL, 
	pdf_split_mode VARCHAR(16) NOT NULL, 
	fabrary_name VARCHAR, 
	modified_at DATETIME NOT NULL, default_modular_zones JSON, 
	CONSTRAINT ck_deck_format CHECK (format IN ('CC', 'SAGE', 'LL')), 
	CONSTRAINT ck_deck_hero_pitch CHECK (hero_pitch BETWEEN 0 AND 4), 
	CONSTRAINT ck_deck_pdf_split_mode CHECK (pdf_split_mode IN ('infer', 'keep')), 
	CONSTRAINT ck_deck_turn_order_default CHECK (turn_order_default IN ('first', 'second', 'no_preference'))
);
CREATE TABLE "deckversion" (
	id INTEGER NOT NULL, 
	deck_id INTEGER NOT NULL, 
	CONSTRAINT pk_deckversion PRIMARY KEY (id), 
	CONSTRAINT fk_deckversion_deck_id_deck FOREIGN KEY(deck_id) REFERENCES deck (id) ON DELETE CASCADE
);
CREATE TABLE deckversioncard (
	id INTEGER NOT NULL, 
	version_id INTEGER NOT NULL, 
	zone VARCHAR(16) NOT NULL, 
	name VARCHAR NOT NULL, 
	pitch INTEGER NOT NULL, 
	count INTEGER NOT NULL, 
	CONSTRAINT pk_deckversioncard PRIMARY KEY (id), 
	CONSTRAINT ck_deckversioncard_count CHECK (count > 0), 
	CONSTRAINT ck_deckversioncard_pitch CHECK (pitch BETWEEN 0 AND 4), 
	CONSTRAINT fk_deckversioncard_version_id_deckversion FOREIGN KEY(version_id) REFERENCES deckversion (id) ON DELETE CASCADE, 
	CONSTRAINT uq_deckversioncard_key UNIQUE (version_id, zone, name, pitch), 
	CONSTRAINT ck_deckversioncard_zone CHECK (zone IN ('main', 'default_loadout', 'side_cards', 'side_equipment', 'demi_heroes'))
);
CREATE TABLE disabledrulerow (
	id INTEGER NOT NULL, 
	matchup_id INTEGER NOT NULL, 
	rule_id VARCHAR NOT NULL, 
	CONSTRAINT pk_disabledrulerow PRIMARY KEY (id), 
	CONSTRAINT fk_disabledrulerow_matchup_id_matchuprow FOREIGN KEY(matchup_id) REFERENCES matchuprow (id) ON DELETE CASCADE, 
	CONSTRAINT fk_disabledrulerow_rule_id_rulerow FOREIGN KEY(rule_id) REFERENCES rulerow (id) ON DELETE CASCADE, 
	CONSTRAINT uq_disabledrulerow_key UNIQUE (matchup_id, rule_id)
);
CREATE TABLE "fabrarymatchuprow" (
	id INTEGER NOT NULL, 
	deck_id INTEGER NOT NULL, 
	name VARCHAR NOT NULL, 
	matchup_json TEXT NOT NULL, 
	held BOOLEAN NOT NULL, 
	CONSTRAINT pk_fabrarymatchuprow PRIMARY KEY (id), 
	CONSTRAINT fk_fabrarymatchuprow_deck_id_deck FOREIGN KEY(deck_id) REFERENCES deck (id) ON DELETE CASCADE
);
CREATE TABLE importwarningrow (
	id INTEGER NOT NULL, 
	matchup_id INTEGER NOT NULL, 
	position INTEGER NOT NULL, 
	message TEXT NOT NULL, 
	CONSTRAINT pk_importwarningrow PRIMARY KEY (id), 
	CONSTRAINT ck_importwarningrow_position CHECK (position >= 0), 
	CONSTRAINT fk_importwarningrow_matchup_id_matchuprow FOREIGN KEY(matchup_id) REFERENCES matchuprow (id) ON DELETE CASCADE, 
	CONSTRAINT uq_importwarningrow_position UNIQUE (matchup_id, position)
);
CREATE TABLE matchupnoticerow (
	id INTEGER NOT NULL, 
	deck_id INTEGER NOT NULL, 
	kind VARCHAR(16) NOT NULL, 
	hero_name VARCHAR NOT NULL, 
	CONSTRAINT pk_matchupnoticerow PRIMARY KEY (id), 
	CONSTRAINT fk_matchupnoticerow_deck_id_deck FOREIGN KEY(deck_id) REFERENCES deck (id) ON DELETE CASCADE, 
	CONSTRAINT uq_matchupnoticerow_key UNIQUE (deck_id, kind, hero_name), 
	CONSTRAINT ck_matchupnoticerow_kind CHECK (kind IN ('suggested', 'archived', 'restored'))
);
CREATE TABLE "matchuprow" (
	id INTEGER NOT NULL, 
	deck_id INTEGER NOT NULL, 
	hero_name VARCHAR NOT NULL, 
	turn_order VARCHAR(16), 
	fat_deck BOOLEAN NOT NULL, 
	fabrary_name VARCHAR, 
	note TEXT NOT NULL, 
	archived BOOLEAN NOT NULL, 
	kind VARCHAR(16) NOT NULL, 
	variant_name VARCHAR NOT NULL, 
	CONSTRAINT pk_matchuprow PRIMARY KEY (id), 
	CONSTRAINT ck_matchuprow_kind CHECK (kind IN ('plain', 'first', 'second', 'custom')), 
	CONSTRAINT uq_matchuprow_plan UNIQUE (deck_id, hero_name, kind, variant_name), 
	CONSTRAINT fk_matchuprow_deck_id_deck FOREIGN KEY(deck_id) REFERENCES deck (id) ON DELETE CASCADE, 
	CONSTRAINT ck_matchuprow_turn_order CHECK (turn_order IN ('first', 'second', 'no_preference'))
);
CREATE TABLE "newcarddismissalrow" (
	id INTEGER NOT NULL, 
	new_card_id INTEGER NOT NULL, 
	hero_name VARCHAR NOT NULL, 
	kind VARCHAR(16) NOT NULL, 
	variant_name VARCHAR NOT NULL, 
	CONSTRAINT pk_newcarddismissalrow PRIMARY KEY (id), 
	CONSTRAINT uq_newcarddismissalrow_key UNIQUE (new_card_id, hero_name, kind, variant_name), 
	CONSTRAINT fk_newcarddismissalrow_new_card_id_newcardrow FOREIGN KEY(new_card_id) REFERENCES newcardrow (id) ON DELETE CASCADE, 
	CONSTRAINT ck_newcarddismissalrow_kind CHECK (kind IN ('plain', 'first', 'second', 'custom'))
);
CREATE TABLE newcardrow (
	id INTEGER NOT NULL, 
	deck_id INTEGER NOT NULL, 
	name VARCHAR NOT NULL, 
	pitch INTEGER NOT NULL, 
	CONSTRAINT pk_newcardrow PRIMARY KEY (id), 
	CONSTRAINT ck_newcardrow_pitch CHECK (pitch BETWEEN 0 AND 4), 
	CONSTRAINT fk_newcardrow_deck_id_deck FOREIGN KEY(deck_id) REFERENCES deck (id) ON DELETE CASCADE, 
	CONSTRAINT uq_newcardrow_key UNIQUE (deck_id, name, pitch)
);
CREATE TABLE opponenttagrow (
	id INTEGER NOT NULL, 
	deck_id INTEGER NOT NULL, 
	hero_name VARCHAR NOT NULL, 
	tag VARCHAR NOT NULL, 
	CONSTRAINT pk_opponenttagrow PRIMARY KEY (id), 
	CONSTRAINT fk_opponenttagrow_deck_id_deck FOREIGN KEY(deck_id) REFERENCES deck (id) ON DELETE CASCADE, 
	CONSTRAINT uq_opponenttagrow_key UNIQUE (deck_id, hero_name, tag)
);
CREATE TABLE pairackrow (
	id INTEGER NOT NULL, 
	deck_id INTEGER NOT NULL, 
	first_rule_id VARCHAR NOT NULL, 
	second_rule_id VARCHAR NOT NULL, 
	CONSTRAINT pk_pairackrow PRIMARY KEY (id), 
	CONSTRAINT ck_pairackrow_pair_order CHECK (first_rule_id < second_rule_id), 
	CONSTRAINT fk_pairackrow_deck_id_deck FOREIGN KEY(deck_id) REFERENCES deck (id) ON DELETE CASCADE, 
	CONSTRAINT fk_pairackrow_first_rule_id_rulerow FOREIGN KEY(first_rule_id) REFERENCES rulerow (id) ON DELETE CASCADE, 
	CONSTRAINT fk_pairackrow_second_rule_id_rulerow FOREIGN KEY(second_rule_id) REFERENCES rulerow (id) ON DELETE CASCADE, 
	CONSTRAINT uq_pairackrow_key UNIQUE (deck_id, first_rule_id, second_rule_id)
);
CREATE TABLE "pendingchoicerow" (
	id INTEGER NOT NULL, 
	deck_id INTEGER NOT NULL, 
	hero_name VARCHAR NOT NULL, 
	cause_ref VARCHAR NOT NULL, 
	choice VARCHAR(16) NOT NULL, 
	kind VARCHAR(16) NOT NULL, 
	variant_name VARCHAR NOT NULL, 
	CONSTRAINT pk_pendingchoicerow PRIMARY KEY (id), 
	CONSTRAINT uq_pendingchoicerow_key UNIQUE (deck_id, hero_name, kind, variant_name, cause_ref), 
	CONSTRAINT ck_pendingchoicerow_kind CHECK (kind IN ('plain', 'first', 'second', 'custom')), 
	CONSTRAINT fk_pendingchoicerow_deck_id_deck FOREIGN KEY(deck_id) REFERENCES deck (id) ON DELETE CASCADE, 
	CONSTRAINT ck_pendingchoicerow_choice CHECK (choice IN ('follow', 'preserve'))
);
CREATE TABLE pendingcorerow (
	id INTEGER NOT NULL, 
	deck_id INTEGER NOT NULL, 
	name VARCHAR NOT NULL, 
	pitch INTEGER NOT NULL, 
	core BOOLEAN NOT NULL, 
	CONSTRAINT pk_pendingcorerow PRIMARY KEY (id), 
	CONSTRAINT ck_pendingcorerow_pitch CHECK (pitch BETWEEN 0 AND 4), 
	CONSTRAINT fk_pendingcorerow_deck_id_deck FOREIGN KEY(deck_id) REFERENCES deck (id) ON DELETE CASCADE, 
	CONSTRAINT uq_pendingcorerow_key UNIQUE (deck_id, name, pitch)
);
CREATE TABLE pendingfixrow (
	id INTEGER NOT NULL, 
	deck_id INTEGER NOT NULL, 
	rule_id VARCHAR NOT NULL, 
	card_name VARCHAR NOT NULL, 
	card_pitch INTEGER NOT NULL, 
	fix VARCHAR(16) NOT NULL, 
	replacement_name VARCHAR, 
	replacement_pitch INTEGER, 
	CONSTRAINT pk_pendingfixrow PRIMARY KEY (id), 
	CONSTRAINT fk_pendingfixrow_deck_id_deck FOREIGN KEY(deck_id) REFERENCES deck (id) ON DELETE CASCADE, 
	CONSTRAINT ck_pendingfixrow_card_pitch CHECK (card_pitch BETWEEN 0 AND 4), 
	CONSTRAINT ck_pendingfixrow_replacement_pitch CHECK (replacement_pitch IS NULL OR replacement_pitch BETWEEN 0 AND 4), 
	CONSTRAINT uq_pendingfixrow_key UNIQUE (deck_id, rule_id, card_name, card_pitch), 
	CONSTRAINT ck_pendingfixrow_fix CHECK (fix IN ('replace', 'clamp', 'fill', 'drop'))
);
CREATE TABLE pendingreviewrow (
	id INTEGER NOT NULL, 
	deck_id INTEGER NOT NULL, 
	at DATETIME NOT NULL, 
	stage_json TEXT NOT NULL, 
	CONSTRAINT pk_pendingreviewrow PRIMARY KEY (id), 
	CONSTRAINT fk_pendingreviewrow_deck_id_deck FOREIGN KEY(deck_id) REFERENCES deck (id) ON DELETE CASCADE, 
	CONSTRAINT uq_pendingreviewrow_deck UNIQUE (deck_id)
);
CREATE TABLE rankingrow (
	id INTEGER NOT NULL, 
	deck_id INTEGER NOT NULL, 
	tag VARCHAR NOT NULL, 
	position INTEGER NOT NULL, 
	name VARCHAR NOT NULL, 
	pitch INTEGER NOT NULL, 
	CONSTRAINT pk_rankingrow PRIMARY KEY (id), 
	CONSTRAINT ck_rankingrow_pitch CHECK (pitch BETWEEN 0 AND 4), 
	CONSTRAINT ck_rankingrow_position CHECK (position >= 0), 
	CONSTRAINT fk_rankingrow_deck_id_deck FOREIGN KEY(deck_id) REFERENCES deck (id) ON DELETE CASCADE, 
	CONSTRAINT uq_rankingrow_card UNIQUE (deck_id, tag, name, pitch), 
	CONSTRAINT uq_rankingrow_position UNIQUE (deck_id, tag, position)
);
CREATE TABLE roletagrow (
	id INTEGER NOT NULL, 
	deck_id INTEGER NOT NULL, 
	name VARCHAR NOT NULL, 
	pitch INTEGER NOT NULL, 
	tag VARCHAR NOT NULL, 
	CONSTRAINT pk_roletagrow PRIMARY KEY (id), 
	CONSTRAINT ck_roletagrow_pitch CHECK (pitch BETWEEN 0 AND 4), 
	CONSTRAINT fk_roletagrow_deck_id_deck FOREIGN KEY(deck_id) REFERENCES deck (id) ON DELETE CASCADE, 
	CONSTRAINT uq_roletagrow_key UNIQUE (deck_id, name, pitch, tag)
);
CREATE TABLE rulerow (
	id VARCHAR NOT NULL, 
	deck_id INTEGER NOT NULL, 
	rule_json TEXT NOT NULL, 
	CONSTRAINT pk_rulerow PRIMARY KEY (id), 
	CONSTRAINT fk_rulerow_deck_id_deck FOREIGN KEY(deck_id) REFERENCES deck (id) ON DELETE CASCADE
);
CREATE TABLE skippedfabraryrow (
	id INTEGER NOT NULL, 
	deck_id INTEGER NOT NULL, 
	name VARCHAR NOT NULL, 
	CONSTRAINT pk_skippedfabraryrow PRIMARY KEY (id), 
	CONSTRAINT fk_skippedfabraryrow_deck_id_deck FOREIGN KEY(deck_id) REFERENCES deck (id) ON DELETE CASCADE, 
	CONSTRAINT uq_skippedfabraryrow_key UNIQUE (deck_id, name)
);
CREATE TABLE stattagrow (
	id INTEGER NOT NULL, 
	deck_id INTEGER NOT NULL, 
	position INTEGER NOT NULL, 
	tag VARCHAR NOT NULL, 
	CONSTRAINT pk_stattagrow PRIMARY KEY (id), 
	CONSTRAINT ck_stattagrow_position CHECK (position >= 0), 
	CONSTRAINT fk_stattagrow_deck_id_deck FOREIGN KEY(deck_id) REFERENCES deck (id) ON DELETE CASCADE, 
	CONSTRAINT uq_stattagrow_position UNIQUE (deck_id, position), 
	CONSTRAINT uq_stattagrow_tag UNIQUE (deck_id, tag)
);
CREATE INDEX ix_rulerow_deck_id ON rulerow (deck_id);
CREATE INDEX ix_deck_fabrary_link ON deck (fabrary_link);
CREATE INDEX ix_deckversion_deck_id ON deckversion (deck_id);
DELETE FROM "sqlite_sequence";
INSERT INTO "sqlite_sequence" VALUES('deck',0);
COMMIT;
