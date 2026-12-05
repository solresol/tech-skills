-- Apply as the board database owner after schema.sql. Keep all reviewed
-- assignments and publishing decisions in the production DB, not in Git.
BEGIN;
CREATE SCHEMA IF NOT EXISTS board_publication;
CREATE TABLE IF NOT EXISTS board_publication.reviewed_names (
  name_key text PRIMARY KEY CHECK (name_key <> '' AND name_key = upper(btrim(name_key)))
);
CREATE TABLE IF NOT EXISTS board_publication.people (
  person_key text PRIMARY KEY CHECK (person_key ~ '^[a-z0-9][a-z0-9-]*$'),
  display_name text NOT NULL CHECK (btrim(display_name) <> ''),
  publish boolean NOT NULL DEFAULT false,
  profile_slug text UNIQUE CHECK (profile_slug ~ '^[a-z0-9][a-z0-9-]*$'),
  CHECK (NOT publish OR profile_slug IS NOT NULL)
);
CREATE TABLE IF NOT EXISTS board_publication.issuer_assignments (
  name_key text NOT NULL REFERENCES board_publication.reviewed_names(name_key),
  cikcode integer NOT NULL CHECK (cikcode > 0),
  person_key text NOT NULL REFERENCES board_publication.people(person_key),
  PRIMARY KEY (name_key, cikcode)
);

-- Preserve the raw observations, including the identifiers needed to review
-- them. Once a name is under review, a new or unassigned issuer fails closed.
CREATE OR REPLACE VIEW board_publication.resolved_mentions AS
SELECT dm.cikcode, dm.accessionnumber, dm.director_name, dm.software_background,
       dm.reason, dm.source_excerpt,
       CASE WHEN person.person_key IS NOT NULL THEN 'person:' || person.person_key
            WHEN reviewed.name_key IS NULL THEN 'name:' || dm.director_name END AS identity_key,
       coalesce(person.display_name, dm.director_name) AS display_name,
       person.profile_slug,
       CASE WHEN reviewed.name_key IS NULL THEN true ELSE coalesce(person.publish, false) END AS publish
FROM public.director_mentions dm
LEFT JOIN board_publication.reviewed_names reviewed
  ON reviewed.name_key = upper(regexp_replace(btrim(dm.director_name), '[[:space:]]+', ' ', 'g'))
LEFT JOIN board_publication.issuer_assignments assigned
  ON assigned.name_key = reviewed.name_key AND assigned.cikcode = dm.cikcode
LEFT JOIN board_publication.people person ON person.person_key = assigned.person_key;

CREATE OR REPLACE VIEW board_publication.public_mentions AS
SELECT cikcode, accessionnumber, director_name, software_background, reason,
       source_excerpt, identity_key, display_name, profile_slug
FROM board_publication.resolved_mentions
WHERE publish AND identity_key IS NOT NULL;
COMMIT;
