// Sample jobs offered from an empty board, so a fresh install has something to explore (SPEC A-5).
// The same five fictional companies the demo starts with (jobledger/seed.py); "Clear sample data"
// removes exactly these records, matched by company name, without touching jobs the user added.
export interface SampleJob {
  company: string; title: string; location: string; pay: string; stage: number; days_ago: number;
  closed: string | null; follow_offset: number | null; note: string;
}
export const SAMPLES: readonly SampleJob[] = [
  { company: 'Northwind Analytics', title: 'Data Analyst', location: 'Remote', pay: '$85-100k', stage: 3, days_ago: 21, closed: null, follow_offset: null, note: 'Panel went well; asked about SQL window functions.' },
  { company: 'Fabrikam Logistics', title: 'Operations Analyst', location: 'Boston, MA', pay: '$78-92k', stage: 2, days_ago: 12, closed: null, follow_offset: null, note: 'Recruiter call booked for Thursday.' },
  { company: 'Contoso Health', title: 'Business Systems Analyst', location: 'Hybrid', pay: '$90-105k', stage: 1, days_ago: 14, closed: null, follow_offset: null, note: 'Applied through the careers page.' },
  { company: 'Tailspin Energy', title: 'Reporting Analyst', location: 'Remote', pay: '', stage: 1, days_ago: 4, closed: null, follow_offset: 3, note: 'Referred by a former coworker.' },
  { company: 'Adventure Works', title: 'Product Analyst', location: 'New York, NY', pay: '$95-110k', stage: 0, days_ago: 1, closed: null, follow_offset: null, note: '' },
];
export const SAMPLE_COMPANIES: ReadonlySet<string> = new Set(SAMPLES.map((s) => s.company));
export const SAMPLE_RESUME = `- Built weekly sales dashboards in Excel and SQL that cut report preparation from two days to three hours
- Wrote SQL queries and Python scripts to clean and join data from four source systems
- Led a process improvement that reduced order errors by 18 percent across two warehouses
- Trained eleven coworkers on the new reporting tools and wrote the documentation
`;
export const SAMPLE_POSTINGS: Record<string, string> = {
  'Northwind Analytics': 'Requirements:\n- Strong SQL skills and experience cleaning and joining data\n- Experience building dashboards and reports for business teams\n- Python scripting for data analysis\n- Experience with Tableau or Power BI\n- Ability to train coworkers and document processes\n',
};
