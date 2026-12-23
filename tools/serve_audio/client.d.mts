type Client = {withOptions(...args: never[]): unknown};
type Options = {signal?: AbortSignal};
type Tokens = {input_tokens: number; output_tokens: number; total_tokens: number};
type Request = {model: string; file: unknown; response_format?: string; stream?: boolean};

export type SpeechResult = {audio: Uint8Array; usage: Tokens | null};
export interface Transcript {
  text: string;
  type?: 'transcript.text.done';
  language?: string;
  duration?: number;
  usage?: Tokens | {type:'duration'; seconds:number};
  [name: string]: unknown;
}

type Result<T> = T extends {stream:true} ? Transcript :
  T extends {response_format:'text' | 'srt' | 'vtt'; stream?:false} ? string :
  T extends {response_format?:'json' | 'diarized_json' | 'verbose_json'} ? Transcript :
  'response_format' extends keyof T ? string | Transcript : Transcript;

/** Aggregate a q4t Speech response in memory. A lost reply cannot be replayed. */
export declare function createSpeech<T extends {model:string; input:string; voice:unknown}>(
  client: Client, request: T, options?: Options,
): Promise<SpeechResult>;
export declare function createTranscription<const T extends Request>(
  client: Client, request: T, options?: Options,
): Promise<Result<T>>;
export declare function createTranslation<const T extends Request & {stream?:never}>(
  client: Client, request: T, options?: Options,
): Promise<Result<T>>;
