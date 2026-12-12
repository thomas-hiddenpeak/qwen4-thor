# Prepare the offline hosted shell interpreter

This build tool prepares a pinned command interpreter for q4t's existing native QuickJS worker. The prepared directory contains `shell.js`, its manifest and the redistribution notices. The native container worker reads its workspace version from `hosted-shell/shell.js` beside the q4t executable and verifies its SHA-256 before entering the sandbox. Direct Responses shell calls use the optional workspace build for offline automatic or referenced containers. The capabilities response reports the installed execution environments.

Use the just-bash Git checkout containing commit `90521ae048d957909000eae53d30220b3c876c01` and the build dependencies below. The compiler reads the pinned Git objects directly. Local changes in the checkout do not enter the artifact. [Upstream source](https://github.com/vercel-labs/just-bash/tree/90521ae048d957909000eae53d30220b3c876c01)

| Build input | Version |
|---|---|
| just-bash | 3.6.4 |
| esbuild | 0.25.12 |
| TypeScript | 5.9.3 |
| re2js | 2.10.0 |
| sprintf-js | 1.1.3 |

```sh
node tools/serve_responses/shell_runtime/prepare.mjs --workspace \
  --upstream /path/to/just-bash \
  --modules /path/to/build-dependencies/node_modules \
  --typescript /path/to/build-dependencies/node_modules/typescript \
  --output build/hosted-shell
```

The script validates the two compiled libraries against the lock, selects 23 offline commands in the upstream registry and verifies the complete output digest before publishing the directory. The build uses the local dependencies and Git objects. Node and the compiler run only during preparation. The optional component uses Apache-2.0 just-bash, MIT re2js and BSD-3-Clause sprintf-js. Keep the `licenses` directory with the asset when distributing it. [Pinned inputs and commands](lock.json) · [Thor worker qualification](../../../docs/evidence/serve-shell-worker-20261212/README.md)

The workspace build maps read-only mounts and filesystem capacity errors to command exits. It observes completed outer statements in the pinned interpreter so Responses can publish real stdout and stderr before the command finishes. Inner redirects and pipeline intermediates stay in the interpreter. Omit `--workspace` to reproduce the earlier standalone observation. [Workspace digest](../../../src/server/contracts/shell_workspace.sha256) · [Tenant file transactions](../../../docs/evidence/serve-shell-workspace-20261212/README.md)
