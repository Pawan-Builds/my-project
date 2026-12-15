# v0.20.1 build status

- Source overlay assembled from the complete reconstructed v0.20 dashboard tree.
- Fixed two broken component import paths in Integrations and Infrastructure.
- Added route landing pages for Workspace, Build, Operate and Manage.
- Added 11 compatibility redirects.
- Added console-specific and global not-found recovery pages.
- Converted internal console anchors to Next.js Link navigation.
- Added `npm run check:routes` and included it in `npm run lint`.
- Static route validation passed: 20 unique destinations checked.
- Relative import check passed.
- TS/TSX syntax check passed for 40 source files.
- Full dependency install/build was not completed because `npm install` timed out in this environment.
- Docker/browser end-to-end testing remains to be run on the target host.
