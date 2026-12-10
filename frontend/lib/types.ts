export type Me = { id: string; email: string; full_name: string; role: string; org_id: string; organization_name: string };
export type Lead = {
  id: string; name: string; industry: string | null; website: string | null; city: string | null; state: string | null;
  country_code: string | null; phone: string | null; email: string | null; verification_status: string;
  website_status: string; stage: string; first_discovered_at: string; source_count: number;
  lead_score: number | null; score_band: string | null;
};
export type LeadDetail = Lead & {
  description: string | null; domain: string | null; social_profiles: Record<string, string>;
  locations: { id: string; address_line: string | null; city: string | null; state: string | null; postal_code: string | null; country_code: string }[];
  contacts: { id: string; kind: string; value: string; verification_status: string }[];
  sources: { id: string; source_type: string; source_name: string; source_url: string | null; reliability: string; collected_at: string }[];
};
export type Page<T> = { items: T[]; total: number; page: number; page_size: number };
export type Country = { code: string; name: string; currency: string; compliance_reviewed: boolean };
export type Stats = {
  totals: Record<string, number>;
  by_country: { label: string; count: number }[]; by_industry: { label: string; count: number }[];
  by_verification: { label: string; count: number }[]; by_stage: { label: string; count: number }[];
  by_source: { label: string; count: number }[]; opportunities: { service: string; count: number }[]; discovered_last_30_days: { date: string; count: number }[];
};
export type ImportResult = {
  batch_id: string; total_rows: number; created: number; merged: number; failed: number;
  issues: { row: number; level: string; message: string }[];
};

export const STAGES = ["new","discovered","analyzed","verified","qualified","contact_eligible","contacted","interested",
  "meeting_scheduled","proposal_sent","negotiation","won","lost","not_interested"];
export const label = (s: string) => s.replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase());
export const COUNTRY_NAMES: Record<string, string> = { IN: "India", US: "United States", CA: "Canada" };

export const SERVICES: Record<string, string> = {
  website_development: "Website development", ecommerce_development: "E-commerce development",
  business_process_automation: "Business process automation", ai_chatbot: "AI chatbot", ai_agent_development: "AI agent",
  crm_development: "CRM development", mobile_app_development: "Mobile app", api_integration: "API integration",
  custom_software: "Custom software", digital_transformation: "Digital transformation",
};
export const BAND_LABEL: Record<string, string> = { hot: "Hot", warm: "Warm", cold: "Cold", low_priority: "Low priority" };
export type Evidence = { key: string; kind: string; text: string };
export type Rec = {
  id: string; service: string; service_label: string; agent: string; confidence: number; confidence_label: string; summary: string;
  evidence: Evidence[]; problems: string[]; pitch: string | null; questions: string[]; next_action: string | null; generated_by: string;
};
export type ScoreResp = {
  scored: boolean; total?: number; band?: string; verification_confidence?: number;
  breakdown?: Record<string, { score: number; max: number; reasons: string[]; unknown: boolean }>;
};
export type Audit = {
  status: string; url: string; final_url: string | null; https: boolean | null; response_ms: number | null; error: string | null; note: string; title: string | null;
  findings: Record<string, { status: string; evidence: string }>; technologies: { name: string; category: string; evidence: string }[];
  pagespeed?: { status: string; performance_score?: number };
};
