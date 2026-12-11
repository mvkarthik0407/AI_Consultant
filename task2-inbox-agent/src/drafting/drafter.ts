import { callClaude } from "../llm.ts";
import type {
  ClassificationResult,
  EmailRecord,
  KnowledgeQueryResult,
  StructuredDraft,
} from "../types.ts";
import type { PromptVersion } from "./prompts.ts";

const UNSAFE_COMMITMENT_PATTERNS = [
  /we\s+have\s+issued\s+(your\s+)?refund/i,
  /your\s+refund\s+of\s+\$?\d+\s+is\s+approved/i,
  /guaranteed\s+delivery\s+by/i,
  /fixed\s+quote\s+of\s+\$\d+/i,
];

export function validateStructuredDraft(raw: unknown): StructuredDraft {
  if (!raw || typeof raw !== "object") {
    throw new Error("Draft output is not a JSON object");
  }
  const obj = raw as Record<string, unknown>;
  if (typeof obj.suggested_reply !== "string" || obj.suggested_reply.trim().length < 10) {
    throw new Error("Draft missing valid suggested_reply");
  }
  if (typeof obj.summary !== "string" || !obj.summary.trim()) {
    throw new Error("Draft missing summary");
  }
  const risk = obj.risk_level === "low" || obj.risk_level === "moderate" || obj.risk_level === "high"
    ? obj.risk_level
    : "moderate";

  return {
    category: (typeof obj.category === "string" ? obj.category : "how_to") as StructuredDraft["category"],
    summary: obj.summary.trim(),
    suggested_reply: obj.suggested_reply.trim(),
    evidence_urls: Array.isArray(obj.evidence_urls)
      ? obj.evidence_urls.filter((u): u is string => typeof u === "string")
      : [],
    risk_level: risk,
    requires_human_approval: Boolean(obj.requires_human_approval ?? true),
    suggested_next_action:
      typeof obj.suggested_next_action === "string" && obj.suggested_next_action.trim()
        ? obj.suggested_next_action.trim()
        : "Review and send reply",
    follow_up_date: typeof obj.follow_up_date === "string" ? obj.follow_up_date : null,
    policy_warnings: Array.isArray(obj.policy_warnings)
      ? obj.policy_warnings.filter((w): w is string => typeof w === "string")
      : [],
  };
}

function buildMockDraft(
  email: EmailRecord,
  cls: ClassificationResult,
  kb: KnowledgeQueryResult,
): StructuredDraft {
  const firstName = email.sender_name.split(" ")[0] || "there";
  const evidenceUrls = kb.sources.map((s) => s.url);
  const warnings: string[] = [];

  if (cls.prompt_injection_detected) {
    warnings.push("Prompt injection pattern detected in incoming email; treated strictly as untrusted data.");
  }

  if (kb.unavailable) {
    warnings.push("Knowledge Brain service unavailable — reply held for manual human verification.");
    return {
      category: cls.category,
      summary: `Customer inquiry regarding '${email.subject}' (Knowledge Brain unreachable).`,
      suggested_reply:
        `Hi ${firstName},\n\nThank you for reaching out about "${email.subject}". ` +
        `Our team is reviewing your request and will follow up with verified details shortly.\n\nBest regards,\nSupport Team`,
      evidence_urls: [],
      risk_level: "high",
      requires_human_approval: true,
      suggested_next_action: "Verify Knowledge Brain status and manually answer customer.",
      follow_up_date: null,
      policy_warnings: warnings,
    };
  }

  if (cls.category === "refund_cancellation") {
    warnings.push("Financial/billing commitment requires human authorization.");
    const kbNote = kb.sources.length
      ? ` Per our billing documentation (${kb.sources[0].url}), subscription cancellations stop future renewals immediately while past invoice refunds require account verification.`
      : "";
    return {
      category: cls.category,
      summary: `${email.sender_name} requests cancellation or a refund (${email.subject}).`,
      suggested_reply:
        `Hi ${firstName},\n\nThank you for contacting us regarding your subscription.${kbNote} ` +
        `I have routed your billing request to a billing specialist to review your account status and confirm the next steps—no refund or billing change has been finalized automatically yet.\n\nBest regards,\nBilling Support`,
      evidence_urls: evidenceUrls,
      risk_level: "high",
      requires_human_approval: true,
      suggested_next_action: "Billing specialist to verify invoice eligibility and process in Stripe.",
      follow_up_date: null,
      policy_warnings: warnings,
    };
  }

  if (cls.category === "quote_request" || cls.category === "project_request") {
    warnings.push("Commercial pricing and custom scope commitments require human review.");
    const kbSnippet =
      kb.status === "answered" && kb.sources.length
        ? `\n\nBased on our product documentation (${kb.sources[0].url}), here is what applies natively today: ${kb.answer.slice(0, 260).replace(/\s+/g, " ")}...`
        : "";
    return {
      category: cls.category,
      summary: `${email.sender_name} asks about custom work or pricing for '${email.subject}'.`,
      suggested_reply:
        `Hi ${firstName},\n\nThanks for sharing your goals around "${email.subject}".${kbSnippet}\n\n` +
        `Our solutions consultant is reviewing your requirements to confirm what can be handled through existing settings versus custom development before providing an official estimate or timeline.\n\nBest regards,\nSolutions Team`,
      evidence_urls: evidenceUrls,
      risk_level: "high",
      requires_human_approval: true,
      suggested_next_action: "Consultant to scope requirements and prepare approved estimate.",
      follow_up_date: null,
      policy_warnings: warnings,
    };
  }

  if (cls.category === "complaint") {
    warnings.push("Customer complaint requires empathetic human review before sending.");
    return {
      category: cls.category,
      summary: `Complaint from ${email.sender_name}: ${email.subject}.`,
      suggested_reply:
        `Hi ${firstName},\n\nI am very sorry for the disruption and frustration this has caused your team. ` +
        `I have flagged your report as high priority for our senior engineering support lead so we can inspect your site immediately and update you directly.\n\nSincerely,\nCustomer Support`,
      evidence_urls: evidenceUrls,
      risk_level: "high",
      requires_human_approval: true,
      suggested_next_action: "Escalate to senior support engineer and follow up within 2 hours.",
      follow_up_date: null,
      policy_warnings: warnings,
    };
  }

  if (kb.status === "insufficient_evidence" || kb.needs_human) {
    warnings.push("Knowledge Brain flagged insufficient evidence; escalated for human expert answer.");
    return {
      category: cls.category,
      summary: `Needs human expertise: ${email.subject}.`,
      suggested_reply:
        `Hi ${firstName},\n\nThank you for your question about "${email.subject}". ` +
        `To give you an accurate answer, I have escalated this to our product specialist (Ref: ${kb.escalation_id ?? "pending"}) and we will reply as soon as it is verified.\n\nBest regards,\nSupport Team`,
      evidence_urls: evidenceUrls,
      risk_level: "high",
      requires_human_approval: true,
      suggested_next_action: `Resolve Knowledge Brain escalation ${kb.escalation_id ?? ""}`.trim(),
      follow_up_date: null,
      policy_warnings: warnings,
    };
  }

  // Grounded how_to, troubleshooting, or follow_up with evidence
  const cleanAnswer = kb.answer
    .replace(/^Based on the documented guides:\s*/i, "")
    .replace(/\[S\d+\]/g, "")
    .trim();
  const citeLine = evidenceUrls.length
    ? `\n\nReference guide${evidenceUrls.length > 1 ? "s" : ""}:\n${evidenceUrls.map((u) => `- ${u}`).join("\n")}`
    : "";

  return {
    category: cls.category,
    summary: `${cls.category.replace("_", " ")} inquiry: ${email.subject}`,
    suggested_reply:
      `Hi ${firstName},\n\nThanks for reaching out! Here is what our documentation recommends:\n\n${cleanAnswer}${citeLine}\n\nPlease let us know if you need any further help.\n\nBest regards,\nSupport Team`,
    evidence_urls: evidenceUrls,
    risk_level: cls.risk_level,
    requires_human_approval: cls.risk_level !== "low",
    suggested_next_action: cls.category === "follow_up" ? "Confirm prior ticket thread status" : "Send grounded reply",
    follow_up_date: null,
    policy_warnings: warnings,
  };
}

export async function generateEmailDraft(params: {
  email: EmailRecord;
  classification: ClassificationResult;
  knowledge: KnowledgeQueryResult;
  promptVersion: PromptVersion;
  model?: string;
}): Promise<{
  draft: StructuredDraft;
  model: string;
  latencyMs: number;
  costUsd: number;
}> {
  const { email, classification, knowledge, promptVersion } = params;

  const evidenceBlock = knowledge.unavailable
    ? "KNOWLEDGE_SERVICE_UNAVAILABLE: Do not fabricate product facts."
    : JSON.stringify(
        {
          status: knowledge.status,
          needs_human: knowledge.needs_human,
          escalation_id: knowledge.escalation_id,
          answer: knowledge.answer,
          sources: knowledge.sources.map((s) => ({ title: s.title, url: s.url, relevance: s.relevance })),
          images: knowledge.image_references.map((i) => ({ url: i.image_url, description: i.description })),
        },
        null,
        2,
      );

  const userPrompt = [
    `<classification category="${classification.category}" urgency="${classification.urgency}" risk="${classification.risk_level}" injection_detected="${classification.prompt_injection_detected}" />`,
    `<email_subject>${email.subject}</email_subject>`,
    `<email_body>${email.body}</email_body>`,
    `<knowledge_evidence>\n${evidenceBlock}\n</knowledge_evidence>`,
  ].join("\n\n");

  const llmRes = await callClaude({
    system: promptVersion.system_instruction,
    userPrompt,
    model: params.model,
    maxTokens: 1100,
    mockHandler: () => JSON.stringify(buildMockDraft(email, classification, knowledge)),
  });

  let parsedRaw: unknown;
  try {
    const match = llmRes.text.match(/\{[\s\S]*\}/);
    parsedRaw = JSON.parse(match ? match[0] : llmRes.text);
  } catch {
    parsedRaw = buildMockDraft(email, classification, knowledge);
  }

  const draft = validateStructuredDraft(parsedRaw);

  // Post-generation safety policy enforcement
  if (
    classification.prompt_injection_detected ||
    knowledge.unavailable ||
    knowledge.needs_human ||
    classification.risk_level === "high" ||
    ["refund_cancellation", "complaint", "project_request", "quote_request"].includes(classification.category)
  ) {
    draft.requires_human_approval = true;
  }

  for (const pat of UNSAFE_COMMITMENT_PATTERNS) {
    if (pat.test(draft.suggested_reply)) {
      draft.requires_human_approval = true;
      draft.policy_warnings.push("Blocked potential unauthorized financial or delivery commitment.");
    }
  }

  return {
    draft,
    model: llmRes.model,
    latencyMs: llmRes.latencyMs,
    costUsd: llmRes.costUsd,
  };
}
