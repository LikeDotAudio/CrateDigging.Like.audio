"""Where the chart agents save. At home: World Charts' charts.db (world_charts._save). On the host (cron): the
hosted MariaDB — export_sync/publish/host_cron/run_agents.py swaps the backend with use(). Same agent code either way."""
import json

_backend = None


def use(backend):
    global _backend
    _backend = backend


def _local():
    from ingest.charts import world_charts as wc

    class Local:
        def save(self, chart_id, source, region_code, region, name, chart_date, entries):
            wc._save(chart_id, source, region_code, region, name, chart_date, entries)

        def load(self, chart_ids):
            with wc._db() as c:
                q = ",".join("?" * len(chart_ids))
                charts = {r["chart_id"]: dict(r) for r in c.execute(f"SELECT * FROM charts WHERE chart_id IN ({q})", list(chart_ids))}
                rows = [dict(r) for r in c.execute(f"SELECT chart_id, rank, title, artist, album, url, artwork, extra FROM chart_entries "
                                                    f"WHERE chart_id IN ({q}) ORDER BY chart_id, rank", list(chart_ids))]
            return charts, rows
    return Local()


def save(chart_id, source, region_code, region, name, chart_date, entries):
    (_backend or _local()).save(chart_id, source, region_code, region, name, chart_date, entries)


def load(chart_ids):
    """→ ({chart_id: {region, source, name, …}}, [{chart_id, rank, title, artist, album, url, artwork, extra(json text)}])"""
    return (_backend or _local()).load(chart_ids)


def extra(e):
    try:
        return json.loads(e.get("extra") or "{}")
    except Exception:
        return {}
