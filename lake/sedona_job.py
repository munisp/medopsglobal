import os
from sedona.spark import SedonaContext

config = (
    SedonaContext.builder()
    .appName("MedOps coverage")
    .config("spark.ui.enabled", "false")
)
if os.getenv("SEDONA_JAR"):
    config = config.config("spark.jars", os.environ["SEDONA_JAR"])
if os.getenv("SPARK_MASTER"):
    config = config.master(os.environ["SPARK_MASTER"])
spark = SedonaContext.create(config.getOrCreate())
spark.read.parquet("warehouse/bronze.parquet").createOrReplaceTempView("points")
spark.sql(
    """WITH hubs AS (SELECT DISTINCT hub_lat, hub_lon FROM points),
pairs AS (SELECT p.region,p.lat,p.lon,h.hub_lat,h.hub_lon,
ST_DistanceSphere(ST_Point(cast(p.lon as double),cast(p.lat as double)),ST_Point(cast(h.hub_lon as double),cast(h.hub_lat as double))) AS meters
FROM points p CROSS JOIN hubs h)
SELECT *,dense_rank() over (partition by region,lat,lon order by meters) AS proximity FROM pairs"""
).write.mode("overwrite").parquet("warehouse/hub_rank")
spark.stop()
