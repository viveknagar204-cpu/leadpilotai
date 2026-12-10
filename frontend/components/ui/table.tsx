export function DataTable({ heads, children, empty, min = 720 }: { heads: string[]; children: React.ReactNode; empty?: string; min?: number }) {
  return (
    <div className="overflow-x-auto rounded-lg bg-surface ring-1 ring-line">
      <table className="w-full text-left text-sm" style={{ minWidth: min }}>
        <thead className="border-b border-line text-[13px] text-muted"><tr>{heads.map((h) => <th key={h} className="px-4 py-2.5 font-medium">{h}</th>)}</tr></thead>
        <tbody className="divide-y divide-line/70">{children}</tbody>
      </table>
      {empty && <p className="px-6 py-10 text-center text-sm text-muted">{empty}</p>}
    </div>
  );
}
export const Card = ({ title, children, actions }: { title: string; children: React.ReactNode; actions?: React.ReactNode }) => (
  <section className="rounded-lg bg-surface p-5 ring-1 ring-line">
    <div className="mb-3 flex items-center justify-between gap-3"><h2 className="font-semibold">{title}</h2>{actions}</div>{children}
  </section>
);
