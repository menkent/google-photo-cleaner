"""Review-UI (Flask): подтверждение Серий и Плохих кандидатов из браузера.

Запуск: gpc review -> http://127.0.0.1:8878
Серии: клик по карточке переключает keep/quarantine, «Подтвердить страницу» фиксирует.
Плохие: отмеченное уходит в карантин, снятое — остаётся.
"""
import pathlib

from flask import Flask, jsonify, render_template_string, request, send_file

PAGE = """<!doctype html><meta charset=utf-8>
<title>gpc review</title>
<style>
body{font:14px system-ui;margin:0;background:#111;color:#ddd}
nav{position:sticky;top:0;background:#222;padding:10px 16px;display:flex;gap:16px;align-items:center;z-index:2}
nav a{color:#8cf;text-decoration:none} nav .on{font-weight:700;color:#fff}
.group{border-bottom:1px solid #333;padding:12px 16px}
.cards{display:flex;flex-wrap:wrap;gap:8px}
.card{position:relative;cursor:pointer;border:3px solid transparent;border-radius:6px}
.card img{height:180px;border-radius:4px;display:block}
.card.keep{border-color:#3c3} .card.quarantine{border-color:#c33;opacity:.55}
.card .tag{position:absolute;left:4px;top:4px;background:#000a;padding:1px 6px;border-radius:4px;font-size:11px}
button{background:#2a6;border:0;color:#fff;padding:8px 14px;border-radius:6px;cursor:pointer;font-size:14px}
.meta{color:#888;margin:4px 0 8px}
.done{color:#3c3;font-weight:700}
</style>
<nav>
 <a href="/series" class="{{ 'on' if mode=='series' }}">Серии ({{counts['series']}})</a>
 {% for c in badcats %}<a href="/bad/{{c}}" class="{{ 'on' if mode=='bad:'+c }}">{{c}} ({{counts['bad:'+c]}})</a>{% endfor %}
 <span style="flex:1"></span>
 <button onclick="confirmPage()">Подтвердить страницу ✓</button>
</nav>
{% for g in groups %}
<div class=group data-gid="{{g.gid}}">
 <div class=meta>{{g.title}}</div>
 <div class=cards>
 {% for f in g.files %}
  <div class="card {{f.action}}" data-did="{{f.did}}" onclick="toggle(this)">
    <img loading=lazy src="/thumb/{{f.fid}}" title="{{f.relpath}} — {{f.reason}}">
    <span class=tag>{{f.reason}}</span>
  </div>
 {% endfor %}
 </div>
</div>
{% endfor %}
{% if not groups %}<p style="padding:40px" class=done>Очередь пуста — всё подтверждено 🎉</p>{% endif %}
{% if groups %}<div style="padding:16px"><button onclick="confirmPage()">Подтвердить страницу ✓</button></div>{% endif %}
<script>
function toggle(el){
  const to = el.classList.contains('quarantine') ? 'keep' : 'quarantine';
  el.classList.remove('keep','quarantine'); el.classList.add(to);
  fetch('/decide',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({did:+el.dataset.did, action:to})});
}
function confirmPage(){
  const dids=[...document.querySelectorAll('.card')].map(e=>+e.dataset.did);
  fetch('/confirm',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({dids})}).then(()=>location.reload());
}
</script>"""

PAGE_SIZE = 25


def make_app(con, cfg):
    app = Flask(__name__)
    root = cfg.paths["archive"]
    thumbs = cfg.paths["state"] / "thumbs"
    thumbs.mkdir(parents=True, exist_ok=True)

    def counts():
        rows = con.execute(
            """SELECT CASE WHEN kind LIKE 'bad:%' THEN kind ELSE 'series' END AS bucket,
                      COUNT(*) AS n FROM decisions
               WHERE status='proposed' GROUP BY bucket"""
        ).fetchall()
        base = {"series": 0}
        base.update({r["bucket"]: r["n"] for r in rows})
        return base

    def badcats():
        return sorted(
            r["kind"][4:]
            for r in con.execute("SELECT DISTINCT kind FROM decisions WHERE kind LIKE 'bad:%'")
        )

    @app.route("/")
    @app.route("/series")
    def series_view():
        gids = [
            r["group_id"]
            for r in con.execute(
                """SELECT group_id, MIN(f.taken_at) t FROM decisions d
                   JOIN files f ON f.id=d.file_id
                   WHERE d.kind='series' AND d.status='proposed'
                   GROUP BY group_id ORDER BY t LIMIT ?""",
                (PAGE_SIZE,),
            )
        ]
        groups = []
        for gid in gids:
            rows = con.execute(
                """SELECT d.id did, d.action, d.reason, f.id fid, f.relpath, f.taken_at
                   FROM decisions d JOIN files f ON f.id=d.file_id
                   WHERE d.group_id=? AND d.kind='series' ORDER BY d.score DESC""",
                (gid,),
            ).fetchall()
            groups.append(
                {"gid": gid, "title": f"{rows[0]['taken_at'][:16]} · {len(rows)} кадров",
                 "files": [dict(r) for r in rows]}
            )
        return render_template_string(
            PAGE, groups=groups, mode="series", counts=counts(), badcats=badcats()
        )

    @app.route("/bad/<cat>")
    def bad_view(cat):
        rows = con.execute(
            """SELECT d.id did, d.action, d.reason, f.id fid, f.relpath
               FROM decisions d JOIN files f ON f.id=d.file_id
               WHERE d.kind=? AND d.status='proposed' ORDER BY d.score LIMIT ?""",
            (f"bad:{cat}", PAGE_SIZE * 4),
        ).fetchall()
        groups = (
            [{"gid": cat, "title": f"Кандидаты «{cat}»", "files": [dict(r) for r in rows]}]
            if rows else []
        )
        return render_template_string(
            PAGE, groups=groups, mode=f"bad:{cat}", counts=counts(), badcats=badcats()
        )

    @app.route("/thumb/<int:fid>")
    def thumb(fid):
        cached = thumbs / f"{fid}.jpg"
        if not cached.exists():
            from PIL import Image, ImageOps

            row = con.execute("SELECT relpath FROM files WHERE id=?", (fid,)).fetchone()
            path = root / row["relpath"]
            if not path.exists():  # уже в карантине — показываем оттуда
                moved = con.execute(
                    "SELECT to_path FROM moves WHERE file_id=? ORDER BY id DESC", (fid,)
                ).fetchone()
                if not moved:
                    return "нет файла", 404
                path = pathlib.Path(moved["to_path"])
            with Image.open(path) as img:
                img = ImageOps.exif_transpose(img)
                img.thumbnail((480, 480))
                img.convert("RGB").save(cached, "JPEG", quality=80)
        return send_file(cached)

    @app.route("/decide", methods=["POST"])
    def decide():
        data = request.get_json()
        con.execute("UPDATE decisions SET action=? WHERE id=?", (data["action"], data["did"]))
        con.commit()
        return jsonify(ok=True)

    @app.route("/confirm", methods=["POST"])
    def confirm():
        dids = request.get_json()["dids"]
        con.executemany(
            "UPDATE decisions SET status='confirmed' WHERE id=? AND status='proposed'",
            [(d,) for d in dids],
        )
        con.commit()
        return jsonify(ok=True)

    return app


def run(con, cfg):
    app = make_app(con, cfg)
    host, port = cfg["review"]["host"], cfg["review"]["port"]
    print(f"[review] откройте http://{host}:{port}")
    app.run(host=host, port=port, threaded=False)
