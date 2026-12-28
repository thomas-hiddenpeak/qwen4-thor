# Prepare the legacy offline hosted shell interpreter

Run these steps from a [pinned qualification checkout](../../../docs/DEVELOPMENT_WORKSPACE.md)
or the original issuing revision. Keep build outputs within that checkout.
The native engine checkout does not contain `prepare.mjs` or `workspace_shell.js`.

These steps apply to rev796 and explicit legacy builds with
`-DQ4T_ENABLE_LEGACY_SHELL=ON`. The [default C++ worker](../../../docs/evidence/native-shell-promotion-20261227/README.md)
uses no JavaScript sidecar. Keep the asset with the legacy generation for rollback.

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

A release that declares the offline hosted environments packages the prepared directory next to the selected executable, or accepts it through `--hosted-shell-dir DIR` on either service preparation entry point. The packager verifies the interpreter, manifest and five redistribution files against the pinned distribution. It retains the engine's verified source manifest for repacking after the original build has been removed. A local-only release continues to use the client shell.

The standalone published executable resolves the same asset in its own publication generation. Service checks expose the packaged files under `hosted_shell_files`. If the interpreter is lost, the live capabilities advertise the local environment, regular Chat stays ready, and reinstalling the exact bytes enables hosted execution on the existing model process. [Package, publication and live failure evidence](../../../docs/evidence/serve-hosted-shell-package-20261212/README.md)
