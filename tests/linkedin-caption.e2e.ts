import { describe, test, expect } from 'e2e';
import { existsSync, readFileSync, readdirSync } from 'node:fs';
import { parseCaption, mergeCaption } from '../scripts/linkedin_publish.mjs';

function allEditions() {
  const dates = [];
  for (const year of readdirSync('editions')) {
    if (!/^\d{4}$/.test(year)) continue;
    for (const month of readdirSync(`editions/${year}`)) {
      if (!/^\d{2}$/.test(month)) continue;
      for (const day of readdirSync(`editions/${year}/${month}`)) {
        if (!/^\d{2}$/.test(day)) continue;
        const dir = `editions/${year}/${month}/${day}`;
        if (existsSync(`${dir}/linkedin-caption.txt`)) dates.push(`${year}/${month}/${day}`);
      }
    }
  }
  return dates.sort();
}

function latestEdition() {
  return allEditions().at(-1);
}

describe('LinkedIn caption contract', () => {
  test('merges the source block into a commentary that fits the post limit', () => {
    const date = latestEdition();
    expect(date).toBeDefined();
    const raw = readFileSync(`editions/${date}/linkedin-caption.txt`, 'utf8');
    const { commentary, firstComment } = parseCaption(raw);
    const merged = mergeCaption(commentary, firstComment);

    expect(commentary.length).toBeGreaterThan(0);
    expect(firstComment.length).toBeGreaterThan(0);
    expect(merged.length).toBeLessThanOrEqual(3000);
    expect(merged).toContain('Primary links:');
    expect(merged).not.toContain('FIRST COMMENT');
    expect(merged).not.toContain('in the first comment below');
  });

  test('every edition merges under the 3,000-character limit', () => {
    const editions = allEditions();
    expect(editions.length).toBeGreaterThan(0);
    for (const date of editions) {
      const { commentary, firstComment } = parseCaption(
        readFileSync(`editions/${date}/linkedin-caption.txt`, 'utf8'),
      );
      const merged = mergeCaption(commentary, firstComment);
      expect(merged.length, `${date} merged caption`).toBeLessThanOrEqual(3000);
      expect(merged).not.toContain('FIRST COMMENT');
    }
  });
});
