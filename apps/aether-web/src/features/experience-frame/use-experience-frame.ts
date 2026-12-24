/**
 * Reads one governed 360 frame for a subject through the authenticated REST
 * client. The tenant comes from the session, never from this hook's input.
 * A frame that breaks the frame contract (frame-contract.ts) is an error,
 * never shown: the page cannot display a slot for another subject, a slot it
 * did not ask for, or content the server withheld.
 */

import { useQuery } from '@aether/ui';
import { useGraphContext } from '@aether/ui/exploration';
import { restClient } from '@aether-app/lib/api/rest/client';
import {
  experienceFrameResponseSchema,
  type ExperienceFrameRequest,
} from './experience-frame-types';
import { frameContractViolationCodes, type FrameContractRequest } from './frame-contract';

export function useExperienceFrame(request: ExperienceFrameRequest, options?: { readonly enabled?: boolean }) {
  const { scope } = useGraphContext();
  const tenantId = scope.tenant_id;
  const slotKey = request.requestedSlotIds?.join(',') ?? '';
  return useQuery({
    key: `experience-frame:${encodeURIComponent(tenantId)}:${request.surfaceId}:${encodeURIComponent(request.subject.kind)}:${encodeURIComponent(request.subject.id)}:${slotKey}:${request.asOf ?? ''}`,
    fetcher: async () => {
      const body: FrameContractRequest = {
        surfaceId: request.surfaceId,
        subject: request.subject,
        ...(request.requestedSlotIds ? { requestedSlotIds: [...request.requestedSlotIds] } : {}),
        ...(request.asOf ? { asOf: request.asOf } : {}),
      };
      const frame = await restClient.post('/v1/experience360/frames', experienceFrameResponseSchema, body);
      const codes = frameContractViolationCodes(frame, body);
      if (codes.length > 0) {
        throw new Error(`The ${request.surfaceId} frame does not match its contract (${codes.join(', ')}).`);
      }
      return frame;
    },
    enabled: Boolean(tenantId && request.subject.id && (options?.enabled ?? true)),
    staleTime: 30_000,
  });
}
