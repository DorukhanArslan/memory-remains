"""A serverless chatbot using one PostgreSQL connection per request, without a model key."""

from __future__ import annotations

import json
import os
from uuid import uuid4

import psycopg
from psycopg import sql

from memory_remains.project_name import ENV_PREFIX
from memory_remains.application import ApplicationMemory, NativePostgresStorage


def reply(messages: list[dict[str, str]]) -> str:
    """An offline answer stub. A host can send the same messages to its chat model."""
    if len(messages) == 1:
        return "I have no saved details for this question."
    _, payload = messages[0]["content"].split("\n", 1)
    return "I remember this detail. " + json.loads(payload)[0]["text"]


def handle_request(
    dsn: str,
    schema: str,
    *,
    tenant: str,
    subject: str,
    chat: str,
    message: str,
    approved_id: str | None = None,
    private: bool = False,
) -> str:
    """The host authenticates the tenant and subject and approves facts before calling."""
    with psycopg.connect(dsn) as connection:
        connection.execute(
            sql.SQL("SET LOCAL search_path TO {}, public").format(sql.Identifier(schema))
        )
        storage = NativePostgresStorage(connection, tenant_id=tenant)
        with ApplicationMemory.open(storage=storage, subject_id=subject) as app:
            with app.session(session_id=chat, private=private) as session:
                if approved_id and not session.private:
                    session.remember(message, reference_id=approved_id)
                    return "Saved."
                messages = session.recall(message, token_budget=250).messages
    # Release the connection and finish the database transaction before model work.
    return reply(messages)


def main() -> None:
    dsn = os.environ[ENV_PREFIX + "TEST_POSTGRES_DSN"]
    schema = "chat_demo_" + uuid4().hex
    name = sql.Identifier(schema)
    with psycopg.connect(dsn, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE SCHEMA {}").format(name))
        try:
            # Install once during deployment. Production requests only perform CRUD.
            admin.execute(sql.SQL("SET search_path TO {}, public").format(name))
            NativePostgresStorage(admin, tenant_id="team").initialize()
            for who, project in (("alex", "Snowdrop"), ("sam", "Sunflower")):
                print(
                    who,
                    handle_request(
                        dsn,
                        schema,
                        tenant="team",
                        subject=who,
                        chat="first",
                        approved_id="turn-1",
                        message=f"My project is named {project}.",
                    ),
                )
            for who in ("sam", "alex"):
                print(
                    who,
                    handle_request(
                        dsn,
                        schema,
                        tenant="team",
                        subject=who,
                        chat="second",
                        message="What is my project called?",
                    ),
                )
            print(
                "private",
                handle_request(
                    dsn,
                    schema,
                    tenant="team",
                    subject="alex",
                    chat="private",
                    private=True,
                    message="What is my project called?",
                ),
            )
        finally:
            admin.execute(sql.SQL("DROP SCHEMA {} CASCADE").format(name))


if __name__ == "__main__":
    main()
