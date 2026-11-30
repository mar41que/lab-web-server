-- Optional, isolated synthetic exercises. Run as postgres, once.
CREATE ROLE lab_training LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION;
\password lab_training
CREATE DATABASE lab_training;
REVOKE CONNECT ON DATABASE lab_training FROM PUBLIC;
GRANT CONNECT ON DATABASE lab_training TO lab_training;
\connect lab_training
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
CREATE TABLE demo_items(id integer PRIMARY KEY, label text NOT NULL);
INSERT INTO demo_items VALUES (1,'Demo notebook'),(2,'Demo keyboard'),(3,'Demo monitor');
CREATE TABLE demo_notes(id integer PRIMARY KEY, owner_name text NOT NULL, body text NOT NULL);
INSERT INTO demo_notes VALUES (1,'lab_user','Synthetic note A'),(2,'lab_other','Synthetic note B');
GRANT USAGE ON SCHEMA public TO lab_training;
GRANT SELECT ON demo_items,demo_notes TO lab_training;
ALTER ROLE lab_training SET default_transaction_read_only = on;
ALTER ROLE lab_training SET statement_timeout = '1500ms';
