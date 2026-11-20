# Driver app site

The driver app on its own address (for example https://coldchain-driver.vercel.app).
It is built from the same code as the office app (`frontend/`, with `VITE_APP=driver`) and forwards every `/api`
request to the office site's backend, so both use one database and always show the same day.

On Vercel this folder is a second project with **Root Directory** set to `driver-site`.
The office project needs `DRIVER_APP_URL` set to this site's address, so the backend accepts changes made from here.
