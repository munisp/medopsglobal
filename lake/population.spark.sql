-- Run from a job directory with approved pilot.parquet as a Spark input.
CREATE OR REPLACE TEMP VIEW plan_rows USING parquet OPTIONS (path 'pilot.parquet');
SELECT network, stratum, count(*) AS members, sum(observed) AS observed,
       sum(prior) AS prior, avg(visits) AS average_visits
FROM plan_rows GROUP BY network,stratum HAVING count(*)>=11 ORDER BY network,stratum;
