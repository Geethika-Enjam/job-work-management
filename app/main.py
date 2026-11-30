from contextlib import asynccontextmanager
from datetime import date
from fastapi import FastAPI, HTTPException, Query

from . import service
from .db import initialize
from .schemas import AdjustmentCreate, DispatchCreate, OrderCreate, ReversalCreate, ReturnCreate


@asynccontextmanager
async def lifespan(app):
    initialize()
    yield


app = FastAPI(title='Job Work Management API', version='1.0.0', lifespan=lifespan)


def result(action, *args, **kwargs):
    try: return action(*args, **kwargs)
    except service.AdjustmentConflictError as exc: raise HTTPException(status_code=409, detail=str(exc)) from exc
    except service.DomainError as exc: raise HTTPException(status_code=409 if 'exceeds' in str(exc) or 'exists' in str(exc) else 404, detail=str(exc)) from exc


@app.get('/health')
def health(): return {'status': 'ok'}


@app.post('/orders', status_code=201)
def create_order(payload: OrderCreate): return result(service.create_order, payload)


@app.get('/orders')
def list_orders(subcontractor: str | None = None, overdue: bool | None = None, status: str | None = Query(default=None)): return service.list_orders(subcontractor=subcontractor, overdue=overdue, status_filter=status)


@app.get('/orders/{order_id}')
def get_order(order_id: int): return result(service.get_order, order_id)


@app.post('/orders/{order_id}/dispatches', status_code=201)
def dispatch(order_id: int, payload: DispatchCreate): return result(service.add_dispatch, order_id, payload)


@app.post('/orders/{order_id}/returns', status_code=201)
def return_material(order_id: int, payload: ReturnCreate): return result(service.add_return, order_id, payload)


@app.post('/orders/{order_id}/dispatches/{entry_id}/reversal', status_code=201)
def dispatch_reversal(order_id: int, entry_id: int, payload: ReversalCreate): return result(service.reverse_dispatch, order_id, entry_id, payload.notes)


@app.post('/orders/{order_id}/returns/{entry_id}/reversal', status_code=201)
def return_reversal(order_id: int, entry_id: int, payload: ReversalCreate): return result(service.reverse_return, order_id, entry_id, payload.notes)


@app.post('/orders/{order_id}/dispatches/{entry_id}/adjustment', status_code=201)
def dispatch_adjustment(order_id: int, entry_id: int, payload: AdjustmentCreate):
    if payload.original_entry_id != entry_id: raise HTTPException(status_code=422, detail='path and original_entry_id must match')
    return result(service.adjust_dispatch, order_id, payload)


@app.post('/orders/{order_id}/returns/{entry_id}/adjustment', status_code=201)
def return_adjustment(order_id: int, entry_id: int, payload: AdjustmentCreate):
    if payload.original_entry_id != entry_id: raise HTTPException(status_code=422, detail='path and original_entry_id must match')
    return result(service.adjust_return, order_id, payload)


@app.get('/orders/{order_id}/history')
def order_history(order_id: int): return result(service.history, order_id)


@app.get('/subcontractors/summary')
def summaries(): return service.subcontractor_summary()
