// The relay as a function in a service with the Workers API: export default {fetch(request, env)}
import {createRelay} from "./relay.js";

let relay;

export default {
  fetch(request, env) {
    relay ||= createRelay({account: env.FIREBASE_SERVICE_ACCOUNT});
    return relay(request, request.headers.get("cf-connecting-ip") || "");
  },
};
