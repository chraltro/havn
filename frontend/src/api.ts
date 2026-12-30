import { signIn } from "./api/request";
import { assistant } from "./api/assistant";
import { people } from "./api/people";
import { files } from "./api/files";
import { models } from "./api/models";
import { runs } from "./api/runs";
import { data } from "./api/data";
import { project } from "./api/project";
import { connectors } from "./api/connectors";
import { jobs } from "./api/jobs";
import { changes } from "./api/changes";
import { quality } from "./api/quality";
import { governance } from "./api/governance";
import { dashboards } from "./api/dashboards";
import { live } from "./api/live";

/** Every call the browser makes to the server, by what it is about. */
export const api = {
  ...signIn,
  ...assistant,
  ...people,
  ...files,
  ...models,
  ...runs,
  ...data,
  ...project,
  ...connectors,
  ...jobs,
  ...changes,
  ...quality,
  ...governance,
  ...dashboards,
  ...live,
};

export type * from "./api/types/dashboards";
export type * from "./api/types/data";
export type * from "./api/types/files";
export type * from "./api/types/jobs";
export type * from "./api/types/live";
export type * from "./api/types/models";
export type * from "./api/types/people";
export type * from "./api/types/pullRequests";
export type * from "./api/types/runs";
export * from "./api/macros";
export * from "./api/request";
