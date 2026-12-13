// Run within an isolated graph database. Supply $version as the dataset hash.
// Place the approved aggregate CSV at the configured import location.
LOAD CSV WITH HEADERS FROM 'file:///graph.csv' AS row
MERGE (s:Evidence {version:$version, name:row.source})
MERGE (d:Category {version:$version, name:row.target})
MERGE (s)-[e:ASSOCIATED_WITH]->(d)
SET e.positive=toInteger(row.positive),e.support=toInteger(row.n),
    e.probability=toFloat(row.conditional_probability);
MATCH (a:Category {version:$version}), (b:Evidence {version:$version})
WHERE b.name = 'HCC.' + a.name
MERGE (a)-[:AS_EVIDENCE]->(b);
