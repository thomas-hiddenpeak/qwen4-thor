import type OpenAI from 'openai';
import {createDecision, type DecisionAnswer} from '../client/write_client.mjs';

export async function choose(client: OpenAI, model: string, signal: AbortSignal) {
  const reply = await createDecision(client, {
    model, input: 'record', prompt_cache_key: 'project',
    questions: [
      {type: 'choice', instructions: 'select', choices: [{value: true}, {value: 'true'}]},
      {type: 'score', instructions: 'rate', levels: [{label: 'no'}, {label: 'yes'}]},
      {type: 'predicate', instructions: 'agree?'},
    ],
  }, {signal});
  return reply.answers.map((answer: DecisionAnswer) => {
    switch (answer.type) {
      case 'choice': return answer.choice;
      case 'predicate': return answer.probability;
      case 'score': return answer.score;
      case 'refusal':
        // @ts-expect-error a refusal has no choice
        answer.choice;
        return null;
    }
  });
}
