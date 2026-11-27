"""Types for values that arrive in a request."""
from __future__ import annotations

import datetime as dt
from typing import Annotated

from pydantic import Field

from app.limits import EARLIEST_DATE, LATEST_DATE

InputDate = Annotated[dt.date, Field(ge=EARLIEST_DATE, le=LATEST_DATE)]
