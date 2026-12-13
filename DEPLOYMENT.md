# Good Ice Cream deployment

`https://goodicecream.miono.live/` uses this repository. Check out a reviewed commit, run `npm ci` and `npm run build` in an isolated CI workspace or as the dedicated `site-goodicecream` account, and publish only Vite's `dist/` output. Release contents belong to `site-goodicecream`; the operator manages the stable `/var/www/goodicecream-site/current` pointer.

Before staging, run `python3 scripts/check-release.py dist` (already part of Game checks). It serves the actual build on loopback and verifies the entry assets, both manifest icon sizes and `/?characters=1`; it does not publish the build. After separately authorized promotion, verify the homepage, its assets and the character route over public HTTPS. Preserve the prior release while publishing. Never ship Node dependencies, environment files, or local project state in the public release.

Use the existing canonical vhost. Do not add a new domain, DNS record, SSH key, or sudo rule in a routine deploy. Keep credentials and data out of the public tree. Stage a pinned commit, check its expected content over TLS, and retain the prior release for rollback. The operator's detailed routing and recovery note is available as `/srv/miono/DEPLOYMENT.md` on Miono.
