"""JSON helpers that keep money as strings on the wire and on disk."""

from __future__ import annotations

import json
from decimal import Decimal

from fastapi.responses import JSONResponse


class MonetaryEncoder(json.JSONEncoder):
    """Encode Decimals as strings ("1234.56"), never as floats."""

    def default(self, o: object) -> object:
        if isinstance(o, Decimal):
            return str(o)
        if hasattr(o, "isoformat"):  # date/datetime
            return o.isoformat()
        return super().default(o)


class MoneyJSONResponse(JSONResponse):
    def render(self, content: object) -> bytes:
        return json.dumps(content, cls=MonetaryEncoder).encode("utf-8")


def dumps(obj: object) -> str:
    return json.dumps(obj, cls=MonetaryEncoder, indent=2)
