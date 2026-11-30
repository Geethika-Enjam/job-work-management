from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from pathlib import Path
import pytest
from fastapi.testclient import TestClient

from app.db import initialize
from app.main import app
from app import service


@pytest.fixture()
def client(tmp_path, monkeypatch):
    db = tmp_path / 'test.db'
    monkeypatch.setattr('app.db.DATABASE_PATH', db)
    service.DATABASE_PATH = db
    initialize(db)
    with TestClient(app) as test_client:
        yield test_client


def order(client, quantity=10, order_number='OW-1'):
    return client.post('/orders', json={'order_number': order_number, 'description': 'machining', 'subcontractor': 'Acme', 'total_quantity': quantity, 'due_date': str(date.today() - timedelta(days=1))}).json()


def test_over_dispatch_is_rejected(client):
    item = order(client, 10)
    assert client.post(f"/orders/{item['id']}/dispatches", json={'challan_number': 'DC-1', 'quantity': 11}).status_code == 409


def test_over_return_is_rejected_and_reconciles(client):
    item = order(client)
    client.post(f"/orders/{item['id']}/dispatches", json={'challan_number': 'DC-1', 'quantity': 10})
    assert client.post(f"/orders/{item['id']}/returns", json={'accepted_quantity': 11}).status_code == 409
    response = client.post(f"/orders/{item['id']}/returns", json={'accepted_quantity': 6, 'rejected_quantity': 1, 'rework_quantity': 2, 'scrap_quantity': 1})
    assert response.status_code == 201
    data = client.get(f"/orders/{item['id']}").json()['reconciliation']
    assert data['accepted'] == 6
    assert data['rejected'] == 1
    assert data['rework'] == 2
    assert data['scrap'] == 1
    assert data['total_returned'] == 10
    assert data['pending'] == 0


def test_dispatch_reversal_is_audit_entry(client):
    item = order(client)
    entry = client.post(f"/orders/{item['id']}/dispatches", json={'challan_number': 'DC-1', 'quantity': 4}).json()
    reversal = client.post(f"/orders/{item['id']}/dispatches/{entry['id']}/reversal", json={'original_entry_id': entry['id']})
    assert reversal.status_code == 201 and reversal.json()['original_entry_id'] == entry['id']
    assert client.get(f"/orders/{item['id']}").json()['reconciliation']['total_dispatched'] == 0


def test_return_reversal_is_separate_audit_entry_and_updates_reconciliation(client):
    item = order(client)
    client.post(f"/orders/{item['id']}/dispatches", json={'challan_number': 'DC-1', 'quantity': 10})
    original = client.post(f"/orders/{item['id']}/returns", json={'accepted_quantity': 6}).json()

    response = client.post(
        f"/orders/{item['id']}/returns/{original['id']}/reversal",
        json={'original_entry_id': original['id']},
    )

    assert response.status_code == 201
    reversal = response.json()
    assert reversal['id'] != original['id']
    assert reversal['entry_type'] == 'reversal'
    assert reversal['original_entry_id'] == original['id']
    data = client.get(f"/orders/{item['id']}").json()['reconciliation']
    assert data['accepted'] == 0
    assert data['total_returned'] == 0
    assert data['pending'] == 10


def test_adjustment_references_original_entry(client):
    item = order(client)
    entry = client.post(f"/orders/{item['id']}/dispatches", json={'challan_number': 'DC-1', 'quantity': 4}).json()
    response = client.post(f"/orders/{item['id']}/dispatches/{entry['id']}/adjustment", json={'original_entry_id': entry['id'], 'quantity': 2})
    assert response.status_code == 201 and response.json()['original_entry_id'] == entry['id']


def test_return_adjustment_references_original_entry_and_respects_pending(client):
    item = order(client)
    client.post(f"/orders/{item['id']}/dispatches", json={'challan_number': 'DC-1', 'quantity': 10})
    original = client.post(f"/orders/{item['id']}/returns", json={'accepted_quantity': 4}).json()

    response = client.post(
        f"/orders/{item['id']}/returns/{original['id']}/adjustment",
        json={'original_entry_id': original['id'], 'rejected_quantity': 2},
    )

    assert response.status_code == 201
    assert response.json()['original_entry_id'] == original['id']
    data = client.get(f"/orders/{item['id']}").json()['reconciliation']
    assert data['accepted'] == 4
    assert data['rejected'] == 2
    assert data['total_returned'] == 6
    assert data['pending'] == 4

    invalid = client.post(
        f"/orders/{item['id']}/returns/{original['id']}/adjustment",
        json={'original_entry_id': original['id'], 'accepted_quantity': 5},
    )
    assert invalid.status_code == 409


def test_negative_dispatch_adjustment_decreases_net_and_rejects_invalid_quantity(client):
    item = order(client)
    dispatch = client.post(f"/orders/{item['id']}/dispatches", json={'challan_number': 'DC-1', 'quantity': 6}).json()

    response = client.post(
        f"/orders/{item['id']}/dispatches/{dispatch['id']}/adjustment",
        json={'original_entry_id': dispatch['id'], 'quantity': -2},
    )

    assert response.status_code == 201
    assert response.json()['quantity'] == -2
    assert client.get(f"/orders/{item['id']}").json()['reconciliation']['total_dispatched'] == 4

    invalid = client.post(
        f"/orders/{item['id']}/dispatches/{dispatch['id']}/adjustment",
        json={'original_entry_id': dispatch['id'], 'quantity': -5},
    )
    assert invalid.status_code == 409


def test_status_and_overdue_filter(client):
    item = order(client, 100, 'STATUS-1')
    assert client.get('/orders?overdue=true').json()[0]['id'] == item['id']
    assert client.get(f"/orders/{item['id']}").json()['status'] == 'Open'

    client.post(f"/orders/{item['id']}/dispatches", json={'challan_number': 'DC-1', 'quantity': 60})
    assert client.get(f"/orders/{item['id']}").json()['status'] == 'Partially Dispatched'

    client.post(f"/orders/{item['id']}/returns", json={'accepted_quantity': 40})
    data = client.get(f"/orders/{item['id']}").json()
    assert data['status'] == 'Partially Returned'
    assert data['reconciliation']['pending'] == 20

    client.post(f"/orders/{item['id']}/dispatches", json={'challan_number': 'DC-2', 'quantity': 40})
    assert client.get(f"/orders/{item['id']}").json()['status'] == 'Partially Returned'

    client.post(f"/orders/{item['id']}/returns", json={'accepted_quantity': 60})
    assert client.get(f"/orders/{item['id']}").json()['status'] == 'Closed'

    in_process = order(client, 5, 'STATUS-2')
    client.post(f"/orders/{in_process['id']}/dispatches", json={'challan_number': 'DC-3', 'quantity': 5})
    assert client.get(f"/orders/{in_process['id']}").json()['status'] == 'In Process'


def test_concurrent_returns_only_one_succeeds(client):
    item = order(client, 10)
    client.post(f"/orders/{item['id']}/dispatches", json={'challan_number': 'DC-1', 'quantity': 10})
    def submit():
        return client.post(f"/orders/{item['id']}/returns", json={'accepted_quantity': 6}).status_code
    with ThreadPoolExecutor(max_workers=2) as pool:
        codes = list(pool.map(lambda _: submit(), range(2)))
    assert sorted(codes) == [201, 409]
