import { z } from 'zod';
import { restClient, RestClientError } from '@aether-app/lib/api/rest/client';
import { allowed } from '../ghost-market/api';

const WORLDS = '/v1/choice360/worlds';
export const CHANGES = ['rule', 'permission', 'limit', 'option'] as const;
/** What an address can say about a change, in the order in which it says it. */
export const FIELDS = ['change', 'rule', 'version', 'option', 'allowed', 'amount', 'currency', 'agent', 'from', 'to'] as const;

const askedSchema = z.object({
  change: z.enum(CHANGES), rule: z.string().nullable(), version: z.string().nullable(), option: z.string().nullable(), allowed: z.boolean().nullable(),
  amount: z.string().nullable(), currency: z.string().nullable(), agent: z.string().nullable(),
});
const windowSchema = z.object({ start: z.string().nullable(), end: z.string().nullable() });
const perOption = z.object({ option: z.string(), decisions: z.number() });
const world = {
  window: windowSchema, source_truncated: z.boolean(), asked: askedSchema, state: z.enum(['observed', 'not_observed', 'unknown']),
  counts: z.object({
    decisions: z.number(), unchanged: z.number(), contestable: z.number(), narrowed: z.number(), closed: z.number(), not_replayable: z.number(), not_about_spending: z.number(),
  }),
  not_replayable: z.object({ options_not_recorded: z.number(), rule_not_recorded: z.number(), price_not_recorded: z.number() }),
  opened: z.array(perOption),
  fork: z.array(z.object({ option: z.string(), used: z.number(), opened: z.number(), shut: z.number(), stayed: z.number() })),
  decisions: z.array(z.object({
    decision_ref: z.string(), agent: z.string().nullable(), run: z.string().nullable(), at: z.string().nullable(),
    state: z.enum(['contestable', 'narrowed', 'closed']), used: z.string().nullable(), also_used: z.array(z.string()), opened: z.array(z.string()), shut: z.array(z.string()), list_complete: z.boolean(),
  })),
  decisions_total: z.number(),
  estimate: z.object({
    state: z.enum(['locked', 'unlocked']), reason: z.enum(['too_few', 'not_better', 'few_contestable']).nullable(), scored: z.number(), needed: z.number(),
    score: z.number().nullable(), baseline: z.number().nullable(), estimated: z.number(), not_estimated: z.number(),
    shares: z.array(z.object({ option: z.string(), share: z.number() })),
  }),
};
const worldSchema = z.object(world);
const recipe = { recipe_ref: z.string(), saved_at: z.string(), window: windowSchema, asked: askedSchema };
const recipeSchema = z.object(recipe);
const openedSchema = z.object({ ...world, ...recipe, evidence_changed: z.boolean() });
const choicesSchema = z.object({
  rules: z.array(z.object({ rule: z.string(), version: z.string().nullable(), decisions: z.number() })),
  options: z.array(z.object({ name: z.string(), decisions: z.number(), refused: z.number() })), options_total: z.number(),
  currencies: z.array(z.string()), agents: z.array(z.string()),
});

export type Asked = z.infer<typeof askedSchema>;
export type World = z.infer<typeof worldSchema> & Partial<Pick<z.infer<typeof openedSchema>, 'evidence_changed' | 'saved_at'>>;
export type Fork = World['fork'][number];
export type Decision = World['decisions'][number];
export type Choices = z.infer<typeof choicesSchema>;
export type Recipe = z.infer<typeof recipeSchema>;
export type Question = { readonly [name in (typeof FIELDS)[number]]?: string | undefined };

/** Parallel Worlds, with one change when one is given. */
export const worldsOf = (question: Question = {}) =>
  `/explore?${new URLSearchParams([['view', 'worlds'], ...FIELDS.flatMap(name => { const value = question[name]; return value ? [[name, value]] : []; })])}`;
export const recipePage = (ref: string) => `/explore?${new URLSearchParams({ view: 'worlds', recipe: ref })}`;

const one = (ref: string) => `${WORLDS}/recipes/${encodeURIComponent(ref)}`;
export const fetchWorld = (query: string, saved: string | null): Promise<World | 'not_allowed'> =>
  allowed<World>(saved ? restClient.get(one(saved), openedSchema) : restClient.get(`${WORLDS}?${query}`, worldSchema));
export const fetchChoices = (period: string) => allowed(restClient.get(`${WORLDS}/choices${period ? `?${period}` : ''}`, choicesSchema));
export const fetchRecipes = () => allowed(restClient.get(`${WORLDS}/recipes`, z.object({ recipes: z.array(recipeSchema), room: z.number(), can_change: z.boolean() })));
export const deleteRecipe = (ref: string) => restClient.delete(one(ref), z.object({ deleted: z.boolean() }));

/** The saved question, or `'refused'`. Any other failure throws: it is then not known whether it was kept. */
export async function saveRecipe(query: URLSearchParams): Promise<Recipe | 'refused'> {
  const { allowed: may, ...body } = Object.fromEntries(query);
  try {
    return await restClient.post(`${WORLDS}/recipes`, recipeSchema, may === undefined ? body : { ...body, allowed: may === 'true' });
  } catch (error) {
    if (error instanceof RestClientError && error.status >= 400 && error.status < 500) return 'refused';
    throw error;
  }
}
