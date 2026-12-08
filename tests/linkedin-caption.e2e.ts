import { describe, test, expect } from 'e2e';
import { existsSync, readFileSync, readdirSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import {
  parseCaption,
  mergeCaption,
  escapeLittleText,
  promotePagesLink,
  buildBriefingCommentary,
  buildPostBody,
} from '../scripts/linkedin_publish.mjs';

const ROOT = fileURLToPath(new URL('..', import.meta.url));
const EDITIONS = path.join(ROOT, 'editions');

function allEditions() {
  const dates = [];
  for (const year of readdirSync(EDITIONS)) {
    if (!/^\d{4}$/.test(year)) continue;
    for (const month of readdirSync(path.join(EDITIONS, year))) {
      if (!/^\d{2}$/.test(month)) continue;
      for (const day of readdirSync(path.join(EDITIONS, year, month))) {
        if (!/^\d{2}$/.test(day)) continue;
        const dir = path.join(EDITIONS, year, month, day);
        if (existsSync(path.join(dir, 'linkedin-caption.txt'))) dates.push(`${year}/${month}/${day}`);
      }
    }
  }
  return dates.sort();
}

function latestEdition() {
  return allEditions().at(-1);
}

function firstSource(firstComment: string) {
  return firstComment.split('\n').find((line) => line.includes('http'));
}

describe('LinkedIn caption contract', () => {
  test('merges the source block into a commentary that fits the post limit', () => {
    const date = latestEdition();
    expect(date).toBeDefined();
    const raw = readFileSync(path.join(EDITIONS, date, 'linkedin-caption.txt'), 'utf8');
    const { commentary, firstComment } = parseCaption(raw);
    const dropped: string[] = [];
    const merged = mergeCaption(commentary, firstComment, (line) => dropped.push(line));

    const source = firstSource(firstComment);
    expect(source).toBeDefined();
    expect(commentary.length).toBeGreaterThan(0);
    expect(firstComment.length).toBeGreaterThan(0);
    expect(merged.length).toBeLessThanOrEqual(3000);
    expect(escapeLittleText(merged).length).toBeLessThanOrEqual(3000);
    expect(merged).toContain('Primary links:');
    expect(merged).toContain(source!);
    expect(dropped).toHaveLength(0);
    expect(merged).not.toContain('FIRST COMMENT');
    expect(merged).not.toContain('in the first comment below');
  });

  test('every edition keeps its first source and only drops source lines', () => {
    const editions = allEditions();
    expect(editions.length).toBeGreaterThan(0);
    for (const date of editions) {
      const { commentary, firstComment } = parseCaption(
        readFileSync(path.join(EDITIONS, date, 'linkedin-caption.txt'), 'utf8'),
      );
      const dropped: string[] = [];
      const merged = mergeCaption(commentary, firstComment, (line) => dropped.push(line));
      const source = firstSource(firstComment);

      expect(merged.length, `${date} merged caption`).toBeLessThanOrEqual(3000);
      expect(escapeLittleText(merged).length, `${date} escaped caption`).toBeLessThanOrEqual(3000);
      expect(merged, `${date} first source`).toContain(source!);
      expect(merged).not.toContain('FIRST COMMENT');
      for (const line of dropped) {
        expect(line, `${date} dropped line`).toMatch(
          /^(#\d+|\[(TOP REPO|STANDOUT PAPER|TRENDING MODEL|BY THE NUMBERS)\]|entire Primary links block)/,
        );
      }
    }
  });

  test('drops the source block instead of silently truncating body text', () => {
    const dropped: string[] = [];
    const merged = mergeCaption(
      `Intro\n${'y'.repeat(2950)}\n#AI #ML`,
      'source https://a.example',
      (line) => dropped.push(line),
    );
    expect(merged.length).toBeLessThanOrEqual(3000);
    expect(merged).toContain('y'.repeat(100));
    expect(dropped.length).toBeGreaterThan(0);
  });

  test('throws when the body alone exceeds the limit', () => {
    let error: unknown;
    try {
      mergeCaption('x'.repeat(3100), 'source https://a.example');
    } catch (caught) {
      error = caught;
    }
    expect(error).toBeDefined();
    expect(String((error as Error)?.message)).toContain('commentary body');
  });

  test('escapes Little Text reserved characters while keeping hashtags and full-size media', () => {
    const input = [
      "What's cooking (8 DEC 2026) -> [TOP]",
      '#1 Lead story',
      'Full briefing & broadsheet: https://jmcarbo.github.io/ai-trends-daily/editions/2026/12/08/',
      '#AI #OpenSourceAI',
    ].join('\n');

    const promoted = promotePagesLink(input);
    const body = buildPostBody({
      author: 'urn:li:person:test',
      text: promoted,
      media: 'urn:li:image:test123',
      altText: 'AI Trends Daily edition 2026-12-08',
    });

    expect(promoted.split('\n')[2]).toBe(
      'Full briefing & broadsheet: https://jmcarbo.github.io/ai-trends-daily/editions/2026/12/08/',
    );
    expect(body.commentary).toContain('\\(8 DEC 2026\\)');
    expect(body.commentary).toContain('-\\> \\[TOP\\]');
    expect(body.commentary).toContain('\\#1 Lead story');
    expect(body.commentary).toContain('https://jmcarbo.github.io/ai-trends-daily/editions/2026/12/08/');
    expect(body.commentary).toContain('#AI #OpenSourceAI');
    expect(body.content?.media).toEqual({
      id: 'urn:li:image:test123',
      altText: 'AI Trends Daily edition 2026-12-08',
    });
    expect(body.content?.article).toBeUndefined();
  });

  test('builds concise single-line briefing commentary with full-size image', () => {
    const commentary = buildBriefingCommentary('2026-12-08');
    const body = buildPostBody({
      author: 'urn:li:person:test',
      text: commentary,
      media: 'urn:li:image:test123',
      altText: 'AI Trends Daily edition 2026-12-08',
    });

    expect(commentary).toBe('Full briefing & broadsheet: https://jmcarbo.github.io/ai-trends-daily/editions/2026/12/08/');
    expect(body.commentary).toBe(commentary);
    expect(body.content?.media).toEqual({
      id: 'urn:li:image:test123',
      altText: 'AI Trends Daily edition 2026-12-08',
    });
  });
});
