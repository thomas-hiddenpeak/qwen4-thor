import OpenAI from 'openai';
import {singleWriteClient} from '../../../tools/serve_responses/write_client.mjs';
declare const base: OpenAI;
const client = singleWriteClient(base);
const file: string = (await client.files.delete('file_1')).id;
const box: string = (await singleWriteClient(base).containers.create({name:'records'})).id;
const raw: Response = await singleWriteClient(base).files.delete(file).asResponse();
// @ts-expect-error Configure the original before making a disposable view.
client.withOptions({maxRetries:2});
// @ts-expect-error SDK method signatures must be preserved.
client.files.delete(4);
