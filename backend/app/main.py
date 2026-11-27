import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DataError

from app.api import assets, basis, blocks, caro, components, cwip, deferred_tax, depreciation, events, property, reconciliation, schedule_iii, tax_blocks, verification
from app.api.routes import router
from app.errors import ServiceError

app = FastAPI(title="OAK Audit - Fixed Assets & Depreciation", version="0.15.0")
app.include_router(router)
app.include_router(assets.router)
app.include_router(events.router)
app.include_router(blocks.router)
app.include_router(tax_blocks.router)
app.include_router(depreciation.router)
app.include_router(reconciliation.router)
app.include_router(components.router)
app.include_router(verification.router)
app.include_router(property.router)
app.include_router(cwip.router)
app.include_router(basis.router)
app.include_router(caro.router)
app.include_router(schedule_iii.router)
app.include_router(deferred_tax.router)


@app.exception_handler(ServiceError)
async def service_error_handler(_: Request, exc: ServiceError) -> JSONResponse:
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.message})


@app.exception_handler(DataError)
async def unstorable_value_handler(_: Request, exc: DataError) -> JSONResponse:
    """An id or number too large, a name too long, or a hidden "null" character. Logged, in case it is a fault of ours."""
    logging.getLogger("oak").warning("A value could not be stored or searched for: %s", str(exc.orig).splitlines()[0])
    return JSONResponse(status_code=422, content={"detail": (
        "A value is too large, too long, or contains a character that cannot be saved. Nothing was changed.")})

