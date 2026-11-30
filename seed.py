from datetime import date, timedelta
from app.db import initialize, immediate_transaction

initialize()
with immediate_transaction() as db:
    seed_orders = [
        ('JOB-1001', 'CNC shaft machining', 'Precision Works', 100, 10),
        ('JOB-1002', 'Sheet metal bending', 'Metro Fabrication', 50, 20),
        ('JOB-1003', 'Surface coating', 'Precision Works', 75, -5),
        ('JOB-1004', 'Welding assembly', 'Apex Engineering', 40, 30),
    ]
    for number, description, subcontractor, quantity, days in seed_orders:
        db.execute('INSERT OR IGNORE INTO orders(order_number,description,subcontractor,total_quantity,due_date) VALUES (?,?,?,?,?)', (number, description, subcontractor, quantity, (date.today() + timedelta(days=days)).isoformat()))
