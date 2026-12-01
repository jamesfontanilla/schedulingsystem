# Modern UI

This is a separate NiceGUI front end for the school scheduling system. It
reuses the existing SQLite database, domain models, workbook helpers, and
administrator credentials without changing the Tkinter applications.

## Run

From the `school` directory, install the Modern UI dependency and start the
local web app:

```powershell
python -m pip install -r modern-ui\requirements.txt
python modern-ui\main.py
```

Open `http://127.0.0.1:8080`. The app binds to localhost only; it is not exposed
to other computers on the network.

The app uses the existing Admin 1 database by default. To test against another
database, set `SCHOOL_MODERN_UI_DB` to its path before starting the app. If the
path does not exist, the existing database layer initializes a new database
there.

On first use, select an admin area and create its password. Existing
`admin1`/`admin2` credentials are shared with the desktop applications.
