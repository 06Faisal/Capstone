import type { Api } from "./client";
import { httpApi } from "./http";
import { sampleApi } from "./sample";

/** The one place that decides where data comes from. */
export const api: Api = import.meta.env.VITE_API === "http" ? httpApi : sampleApi;
export type * from "./types";
