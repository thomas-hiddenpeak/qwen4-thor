// Read the fixture on stdin, using only files under the supplied package.
import {readFileSync} from 'node:fs';
import {pathToFileURL} from 'node:url';
import {resolve} from 'node:path';

const local = name => import(pathToFileURL(resolve('tools',name)));
const {verifiedProjectTitle,ProjectTitleMismatch} = await local('examples/js/response_project_title.mjs');
const {ResponseStreamProtocolError,ResponseStreamError} = await local('serve_responses/stream_client.mjs');
const answers = {};
for (const [scenario,{reply,...options}] of Object.entries(JSON.parse(readFileSync(0,'utf8')))) {
  try {
    answers[scenario] = verifiedProjectTitle(reply,options);
  } catch (error) {
    if (error instanceof ProjectTitleMismatch) answers[scenario] = 'mismatch';
    else if (error instanceof ResponseStreamError || error instanceof ResponseStreamProtocolError) {
      answers[scenario] = 'invalid';
    } else throw error;
  }
}
console.log(JSON.stringify(answers));
