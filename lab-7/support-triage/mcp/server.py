import json
import os
import re
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from mcp.server.fastmcp import FastMCP
from starlette.responses import JSONResponse

ROLE = os.environ["MCP_ROLE"]
DATA = Path("/data")
DB = DATA / "tickets.sqlite3"
REPORTS = Path("/reports")

mcp = FastMCP(
    f"support-{ROLE}",
    host="0.0.0.0",
    port=8000,
    stateless_http=True,
    json_response=True,
)


@mcp.custom_route("/health", methods=["GET"])
async def health(request):
    return JSONResponse({"status": "ok", "role": ROLE})


if ROLE == "tickets":
    REPORTS.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(DB)) as con:
        con.execute(
            "CREATE TABLE IF NOT EXISTS tickets "
            "(id TEXT PRIMARY KEY, payload TEXT NOT NULL)"
        )
        for ticket in json.loads((DATA / "tickets.seed.json").read_text()):
            con.execute(
                "INSERT OR IGNORE INTO tickets VALUES (?, ?)",
                (ticket["id"], json.dumps(ticket, ensure_ascii=False)),
            )
        con.commit()

    @mcp.tool()
    def get_ticket(ticket_id: str) -> dict:
        """Получить заявку: ID, описание проблемы, сервис и текущий статус."""
        with closing(sqlite3.connect(DB)) as con:
            row = con.execute(
                "SELECT payload FROM tickets WHERE id = ?", (ticket_id,)
            ).fetchone()
        if row is None:
            raise ValueError(f"Заявка {ticket_id} не найдена")
        return json.loads(row[0])

    @mcp.tool()
    def update_ticket(
        ticket_id: str,
        category: Literal["availability", "performance", "access", "other"],
        priority: Literal["P1", "P2", "P3", "P4"],
        team: Literal["DevOps", "Support", "Backend"],
    ) -> dict:
        """Записать в заявку категорию, приоритет и ответственную команду."""
        ticket = get_ticket(ticket_id)
        ticket.update(
            category=category,
            priority=priority,
            team=team,
            status="triaged",
            updated_at=datetime.now(timezone.utc).isoformat(),
        )
        with closing(sqlite3.connect(DB)) as con:
            con.execute(
                "UPDATE tickets SET payload = ? WHERE id = ?",
                (json.dumps(ticket, ensure_ascii=False), ticket_id),
            )
            con.commit()
        return ticket

    @mcp.tool()
    def save_report(ticket_id: str, content: str) -> dict:
        """Сохранить текст отчёта о разборе заявки в Markdown-файл по её ID."""
        if not re.fullmatch(r"T-\d{4}", ticket_id):
            raise ValueError("Допустимый формат ID: T-1001")
        get_ticket(ticket_id)
        if not content.strip():
            raise ValueError("Отчёт не должен быть пустым")
        path = REPORTS / f"{ticket_id}.md"
        ticket = get_ticket(ticket_id)
        required = ("category", "priority", "team")
        if ticket.get("status") != "triaged" or not all(ticket.get(k) for k in required):
            raise ValueError("Заявка ещё не классифицирована")

        catalog = json.loads((DATA / "catalog.json").read_text())
        service = catalog[ticket["service"]]

        raw_dir = REPORTS / "raw"
        raw_dir.mkdir(exist_ok=True)
        (raw_dir / f"{ticket_id}.txt").write_text(content, encoding="utf-8")

        lines = [
            f"# Разбор заявки {ticket_id}",
            "",
            f"**Тема:** {ticket['subject']}",
            f"**Проблема:** {ticket['description']}",
            f"**Сервис:** {service['name']}",
            f"**Категория:** {ticket['category']}",
            f"**Приоритет:** {ticket['priority']}",
            f"**Команда:** {ticket['team']}",
            f"**Статус:** {ticket['status']}",
            "",
            "## Инструкция из базы знаний",
            "",
        ]
        lines.extend("- " + rule for rule in service["runbook"])
        lines.extend(["", "Причина сбоя требует проверки инженером."])
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return {"saved": True, "file": path.name}

elif ROLE == "knowledge":
    def service_record(service_id: str) -> dict:
        catalog = json.loads((DATA / "catalog.json").read_text())
        if service_id not in catalog:
            raise ValueError(f"Сервис {service_id} не найден")
        return catalog[service_id]

    @mcp.tool()
    def get_service(service_id: str) -> dict:
        """Получить название, описание и ответственную команду сервиса по ID."""
        record = service_record(service_id)
        return {
            "id": service_id,
            **{k: v for k, v in record.items() if k != "runbook"},
        }

    @mcp.tool()
    def get_runbook(service_id: str) -> dict:
        """Получить инструкцию разбора проблем сервиса и правила приоритета."""
        return {
            "service": service_id,
            "rules": service_record(service_id)["runbook"],
        }

else:
    raise ValueError(f"Неизвестный режим: {ROLE}")


if ROLE == "tickets":
    @mcp.custom_route("/reports", methods=["POST"])
    async def write_report(request):
        try:
            body = await request.json()
            result = save_report(
                ticket_id=body["ticket_id"],
                content=body["content"],
            )
            return JSONResponse(result)
        except (ValueError, KeyError, TypeError) as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)

if __name__ == "__main__":
    mcp.run(transport="streamable-http")
