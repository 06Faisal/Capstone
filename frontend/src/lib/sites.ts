/**
 * The same code builds two sites (VITE_APP): the office app and the driver app, each on its own address.
 * Both talk to the same backend and database, so they always show the same day.
 */
export const IS_DRIVER_APP = import.meta.env.VITE_APP === "driver";
/** The driver site's address, for the office's link to it, e.g. https://coldchain-driver.vercel.app */
export const DRIVER_APP_URL = /^https:\/\/[a-z0-9.-]+$/i.test(import.meta.env.VITE_DRIVER_URL ?? "") ? (import.meta.env.VITE_DRIVER_URL as string) : "";
