"""
The STAFF DASHBOARD's part of the API (the React app in staff/; docs/STAFF_DASHBOARD.md).

    screens.py   what each screen shows      GET  /dash/{branch_id}/screen/{name}
    actions.py   what each button does       POST /dash/{branch_id}/do/{name}
    ../routers/dash.py                       the addresses, the login check and the permission check

No restaurant rules live here: both files only call app/orders.py, app/bills.py ... exactly like the Streamlit staff app.
"""


class DashError(Exception):
    """Something the person can fix; the text is shown on the screen."""

    def __init__(self, text: str, status: int = 409):
        super().__init__(text)
        self.status = status
