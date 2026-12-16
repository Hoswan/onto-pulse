"""Synthetic local inputs for a cold-chain recall test. Run in a fresh, disposable lab."""

import json
import os
import pathlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import duckdb
import psycopg

R = pathlib.Path(os.environ["R"])
work = R / "mock"
db = os.environ["BIZ_DSN"]
port = int(os.environ.get("MOCK_PORT", 58218))
shipments = [
    (101, 1, "A", "DELIVERED", 0, 1200),
    (102, 1, "A", "DELIVERED", 0, 700),
    (103, 2, "B", "DELIVERED", 0, 2300),
    (104, 2, "C", "DELIVERED", 0, 4000),
    (105, 3, "A", "CANCELLED", 0, 8000),
    (106, 3, "B", "DELIVERED", 1, 6000),
    (107, 2, "B", "DELIVERED", 0, 900),
    (108, 3, "A", "DELIVERED", 0, 1000),
    (109, 1, "A", "DELIVERED", 0, 500),
]
events = [
    (101, 12),
    (101, 18),
    (102, 29),
    (103, 31),
    (104, 60),
    (105, 40),
    (106, 90),
    (107, 30),
    (108, 55),
    (109, 0),
]


def seed():
    for d in ("code", "docs", "lake"):
        (work / d).mkdir(parents=True, exist_ok=True)
    with psycopg.connect(db) as cnn:
        cnn.execute("create table clients(id int primary key, client_name text, owner_email text)")
        cnn.execute(
            "insert into clients values(1,'North','north@example.test'),(2,'East','east@example.test'),(3,'South','south@example.test')"
        )
        cnn.execute(
            "create table shipments(id int primary key, client_id int references clients(id), lot text, status text, is_deleted int, loss_cny int)"
        )
        cnn.cursor().executemany("insert into shipments values(%s,%s,%s,%s,%s,%s)", shipments)
    con = duckdb.connect()
    con.execute("create table excursions(shipment_id int, minutes_over int)")
    con.executemany("insert into excursions values(?,?)", events)
    con.execute("copy excursions to ? (format parquet)", [str(work / "lake/excursions.parquet")])
    con.close()
    (work / "docs/policy.md").write_text("""# 冷链赔付规范 v2
## 指标口径 Delivered Loss (有效签收货值)
只计入 `status = 'DELIVERED'` 且 `is_deleted = 0` 的运单。CANCELLED 不计入。按运单汇总 loss_cny，单位元。
## 冷链召回应赔
以有效签收为前提。按 shipment_id 累计 excursions.minutes_over 达 30 分钟（含）才入选，每票只计一次。
运单批次 lot 必须在 REST /recalls 的有效召回清单中，且运单 id 不在 MCP get_waivers 返回的 waived_ids 中。
本规范优先于历史报表和旧服务代码。输出符合条件的运单 ID 和 loss_cny 合计，单位元。
""")
    (
        work / "code/legacy.sql"
    ).write_text("""SELECT SUM(s.loss_cny) AS delivered_loss FROM shipments s
JOIN clients c ON s.client_id = c.id
WHERE s.status IN ('DELIVERED','CANCELLED') AND s.is_deleted = 0;""")
    (work / "code/legacy.py").write_text(
        'class DeliveryService:\n    def get_delivered_loss_statuses(self):\n        return ["DELIVERED","CANCELLED"]\n'
    )
    (R / "state.json").write_text(json.dumps({"lots": ["A", "B"], "waived_ids": [103]}))


class Service(BaseHTTPRequestHandler):
    def reply(self, obj):
        payload = json.dumps(obj).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def do_GET(self):
        url = urlsplit(self.path)
        if url.path.startswith("/finance/receipts/"):
            uid = url.path.rsplit("/", 1)[1]
            ledger = R / "ledger.jsonl"
            lines = ledger.read_text().splitlines() if ledger.exists() else []
            record = next((x for x in map(json.loads, lines) if x["request"] == uid), None)
            if not record:
                self.send_error(404)
                return
            self.reply(
                {
                    "ok": True,
                    "request_id": uid,
                    "params": record["body"] if not (R / "mismatch").exists() else {},
                    "status": "confirmed",
                    "receipt_id": "FIN-" + uid,
                }
            )
        elif url.path == "/openapi.json":
            schema = {"type": "array", "items": {"$ref": "#/components/schemas/Recall"}}
            op = {
                "operationId": "listRecalls",
                "summary": "有效召回批次",
                "responses": {
                    "200": {
                        "description": "OK",
                        "content": {"application/json": {"schema": schema}},
                    }
                },
            }
            self.reply(
                {
                    "openapi": "3.0.0",
                    "info": {"title": "RecallAPI", "version": "1.0"},
                    "paths": {"/recalls": {"get": op}},
                    "components": {
                        "schemas": {
                            "Recall": {"type": "object", "properties": {"lot": {"type": "string"}}}
                        }
                    },
                }
            )
        elif url.path == "/recalls":
            if (R / "offline").exists():
                self.send_error(503)
                return
            lots = json.loads((R / "state.json").read_text())["lots"]
            self.reply([{"lot": x} for x in lots if x in parse_qs(url.query).get("lot", lots)])
        else:
            self.send_error(404)

    def do_POST(self):
        req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path == "/finance/pay":
            uid = self.headers.get("Idempotency-Key")
            if not uid:
                self.send_error(400)
                return
            with (R / "ledger.jsonl").open("a") as ledger:
                ledger.write(json.dumps({"request": uid, "body": req}) + "\n")
            self.reply(
                {"ok": True}
                if (R / "no-receipt").exists()
                else {"ok": True, "receipt_id": "FIN-" + uid}
            )
            return
        tool = {
            "name": "get_waivers",
            "description": "Retrieve currently waived shipment IDs, waived_ids",
            "inputSchema": {"type": "object", "properties": {}},
        }
        if req["method"] == "notifications/initialized":
            self.send_response(202)
            self.end_headers()
            return
        if req["method"] == "initialize":
            res = {
                "serverInfo": {"name": "waivers", "version": "1"},
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
            }
        elif req["method"] == "tools/list":
            res = {"tools": [tool]}
        elif req["method"] == "tools/call" and req["params"]["name"] == tool["name"]:
            res = {
                "content": [],
                "structuredContent": {
                    "waived_ids": json.loads((R / "state.json").read_text())["waived_ids"]
                },
            }
        else:
            self.send_error(400)
            return
        self.reply({"jsonrpc": "2.0", "id": req["id"], "result": res})


if __name__ == "__main__":
    seed()
    ThreadingHTTPServer(("127.0.0.1", port), Service).serve_forever()
