ALTER TABLE climbing_conditions
    ADD COLUMN mean_saturation REAL CHECK (mean_saturation BETWEEN 0 AND 1);
