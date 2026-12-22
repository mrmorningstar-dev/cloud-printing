import { execSync } from "node:child_process";

/** Every test makes a new account, which the backend allows only 10 times an hour. */
export default () => {
  execSync(`docker compose exec -T redis redis-cli eval "for _, k in ipairs(redis.call('keys', 'limit:*')) do redis.call('del', k) end" 0`, { cwd: "../backend" });
};
