import tkinter as tk
import sys
from pathlib import Path

_ADMIN2_ROOT = Path(__file__).resolve().parent
_PROJECT_ROOT = _ADMIN2_ROOT.parent
sys.path.insert(0, str(_ADMIN2_ROOT))
sys.path.insert(0, str(_PROJECT_ROOT))
import authentication
from admin2_app.shared import Database
from admin2_app.ui import Admin2App  # importing admin2_app puts scheduling_system on sys.path
from scheduling_system.appicon import apply_app_icon


def main() -> None:
    root = tk.Tk()
    root.withdraw()
    apply_app_icon(root)
    db = Database()
    if not authentication.require_login(root, "admin2", db=db):
        db.close()
        root.destroy()
        return
    db.close()
    root.deiconify()
    Admin2App(root, current_user=authentication.LAST_AUTHENTICATED_USER)
    root.mainloop()


if __name__ == "__main__":
    main()
