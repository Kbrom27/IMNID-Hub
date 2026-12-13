/**
 * Ethiopian MoH HMIS monthly reporting periods (21st of previous month to 20th of reporting month).
 * Pagume is rolled into the Meskerem reporting period (Nehase 21 – Meskerem 20).
 * Exact Gregorian dates for the selected year are supplied by /api/hmis/ethiopian-calendar.
 */
export const HMIS_ETH_MONTHS = [
  { val: 1, name: 'Meskerem (Nehase 21 – Meskerem 20)' },
  { val: 2, name: 'Tikimt (Meskerem 21 – Tikimt 20)' },
  { val: 3, name: 'Hidar (Tikimt 21 – Hidar 20)' },
  { val: 4, name: 'Tahsas (Hidar 21 – Tahsas 20)' },
  { val: 5, name: 'Tir (Tahsas 21 – Tir 20)' },
  { val: 6, name: 'Yekatit (Tir 21 – Yekatit 20)' },
  { val: 7, name: 'Megabit (Yekatit 21 – Megabit 20)' },
  { val: 8, name: 'Miazia (Megabit 21 – Miazia 20)' },
  { val: 9, name: 'Ginbot (Miazia 21 – Ginbot 20)' },
  { val: 10, name: 'Sene (Ginbot 21 – Sene 20)' },
  { val: 11, name: 'Hamle (Sene 21 – Hamle 20)' },
  { val: 12, name: 'Nehase (Hamle 21 – Nehase 20)' },
];

export default HMIS_ETH_MONTHS;
