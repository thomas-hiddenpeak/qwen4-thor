export interface CompletionChoice {
  index: number;
  text: string;
  finish_reason: 'length' | 'stop' | 'content_filter';
  logprobs: null | {
    tokens: string[];
    token_logprobs: (number | null)[];
    top_logprobs: (Record<string, number> | null)[];
    text_offset: number[];
  };
}

export interface CompletionResult {
  id: string;
  created: number;
  object: 'text_completion';
  model: string;
  choices: CompletionChoice[];
  usage?: {prompt_tokens: number; completion_tokens: number; total_tokens: number};
}

/** A single POST. Streaming replies are returned only as a complete aggregate. */
export declare function createCompletion<T extends object>(
  client: {withOptions(...args: never[]): unknown},
  request: T extends readonly unknown[] ? never : T,
  options?: {signal?: AbortSignal},
): Promise<CompletionResult>;
