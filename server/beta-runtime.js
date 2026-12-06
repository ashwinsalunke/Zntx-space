import { enableBetaEgress } from "./beta-egress.js";

// Install the broker before compatibility routers capture their fetch implementation.
enableBetaEgress(process.env);
