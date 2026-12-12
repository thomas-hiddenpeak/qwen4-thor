# Prepare the offline hosted shell interpreter

This build tool prepares a pinned command interpreter for q4t's existing native QuickJS worker. The prepared directory contains `shell.js`, its manifest and the redistribution notices. It is a development input for the hosted Responses executor. The current service still requires an execution owner for hosted shell requests.

Use the just-bash Git checkout containing commit `90521ae048d957909000eae53d30220b3c876c01` and the build dependencies below. The compiler reads the pinned Git objects directly. Local changes in the checkout do not enter the artifact. [Upstream source](https://github.com/vercel-labs/just-bash/tree/90521ae048d957909000eae53d30220b3c876c01)

| Build input | Version |
|---|---|
| just-bash | 3.6.4 |
| esbuild | 0.25.12 |
| TypeScript | 5.9.3 |
| re2js | 2.10.0 |
| sprintf-js | 1.1.3 |

```sh
node tools/serve_responses/shell_runtime/prepare.mjs \
  --upstream /path/to/just-bash \
  --modules /path/to/build-dependencies/node_modules \
  --typescript /path/to/build-dependencies/node_modules/typescript \
  --output build/hosted-shell-runtime
```

The script validates the two compiled libraries against the lock, selects 23 offline commands in the upstream registry and verifies the complete output digest before publishing the directory. The build uses the local dependencies and Git objects. Node and the compiler run only during preparation. The optional component uses Apache-2.0 just-bash, MIT re2js and BSD-3-Clause sprintf-js. Keep the `licenses` directory with the asset when distributing it. [Pinned inputs and commands](lock.json) · [Thor worker qualification](../../../docs/evidence/serve-shell-worker-20261212/README.md)
