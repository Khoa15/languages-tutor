import uuid

from sqlalchemy import text

from tutor.db import user_session


async def record_usage(
    user_id: uuid.UUID | str,
    kind: str,
    provider: str,
    model: str,
    input_tokens: int = 0,
    output_tokens: int = 0,
    audio_seconds: float = 0.0,
) -> None:
    async with user_session(user_id) as s:
        await s.execute(
            text(
                "INSERT INTO model_usage (user_id, kind, provider, model, input_tokens, output_tokens, audio_seconds) "
                "VALUES (:u, :k, :p, :m, :i, :o, :a)"
            ),
            {
                "u": user_id,
                "k": kind,
                "p": provider,
                "m": model or "-",
                "i": input_tokens or 0,
                "o": output_tokens or 0,
                "a": audio_seconds or 0.0,
            },  # fmt: skip
        )
