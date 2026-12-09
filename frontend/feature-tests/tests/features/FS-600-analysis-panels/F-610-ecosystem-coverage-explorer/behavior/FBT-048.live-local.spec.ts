import { expect, test, type Page } from '@playwright/test';
import { allowPublicFilesFromLocalApp } from '../../../../support/browser/public-file-cors.ts';
import {
  openScenarioFinder,
  scenarioFinder,
} from '../../../../support/browser/regional-files-in-app.ts';
import { openAppSignedOut } from '../../../../support/browser/test-sign-in.ts';
import { observeLiveReadiness } from '../../../../support/network/live-readiness.ts';
import { narrateCatalogTest } from '../../../../support/reporting/test-narration.ts';

/** Corners of the drawn area, as fractions of the map. The area covers most of central Colombia. */
const areaCorners = [
  [0.33, 0.32],
  [0.62, 0.285],
  [0.69, 0.55],
  [0.47, 0.69],
  [0.31, 0.57],
] as const;

/** The explorer switches to virtual scrolling above this many categories. */
const longListMinimum = 30;
const wheelStepPx = 170;

interface TableReading {
  /** Rows that are not partly under the headings and are at least half inside the list. */
  checkedRows: number;
  nameProblems: string[];
  headingProblems: string[];
}

/** Reads what a person can see in the explorer's table right now. */
function readTable(page: Page): Promise<TableReading> {
  return page.evaluate(() => {
    const wrapper = document.querySelector('#aoi-mec-modal-table-wrapper')!;
    const list = document.querySelector('#aoi-mec-modal-virtual-viewport')!;
    const wrapperBox = wrapper.getBoundingClientRect();
    const headings = [...document.querySelectorAll('#aoi-mec-modal-table-head th')];
    const headingsBottom = Math.max(...headings.map((cell) => cell.getBoundingClientRect().bottom));
    const listBottom = Math.min(wrapperBox.bottom, list.getBoundingClientRect().bottom);
    const isOnTop = (element: Element, box: DOMRect) => {
      const hit = document.elementFromPoint(box.left + box.width / 2, box.top + box.height / 2);
      return hit !== null && element.contains(hit);
    };

    const nameProblems: string[] = [];
    let checkedRows = 0;
    for (const row of document.querySelectorAll('#aoi-mec-modal-virtual-inner-table-body tr')) {
      const rowBox = row.getBoundingClientRect();
      if (rowBox.top < headingsBottom - 1 || (rowBox.top + rowBox.bottom) / 2 >= listBottom)
        continue;
      checkedRows += 1;
      const nameElement = row.querySelector('th strong');
      const name = nameElement?.textContent?.trim() ?? '';
      if (!nameElement || !name) {
        nameProblems.push(`${row.id}: no name`);
        continue;
      }
      const nameBox = nameElement.getBoundingClientRect();
      if (nameBox.top < rowBox.top - 1 || nameBox.bottom > rowBox.bottom + 1) {
        nameProblems.push(
          `"${name}" is ${Math.round(nameBox.top - rowBox.top)} px from the top of its own row`,
        );
      } else if (!isOnTop(row, nameBox)) {
        nameProblems.push(`"${name}" is covered`);
      }
    }

    const headingProblems: string[] = [];
    for (const cell of headings) {
      const text = document
        .createTreeWalker(cell, NodeFilter.SHOW_TEXT, {
          acceptNode: (node) =>
            node.textContent?.trim() ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_SKIP,
        })
        .nextNode();
      if (!text) {
        headingProblems.push(`${cell.id}: no text`);
        continue;
      }
      const range = document.createRange();
      range.selectNodeContents(text);
      const textBox = range.getClientRects()[0];
      const label = text.textContent!.trim();
      if (!textBox || textBox.top < wrapperBox.top - 1)
        headingProblems.push(`"${label}" scrolled out of the table`);
      else if (!isOnTop(cell, textBox)) headingProblems.push(`"${label}" is covered`);
    }
    const headTop = Math.min(...headings.map((cell) => cell.getBoundingClientRect().top));
    if (Math.abs(headTop - wrapperBox.top) > 2) {
      headingProblems.push(
        `headings sit ${Math.round(headTop - wrapperBox.top)} px from the top of the table`,
      );
    }
    return { checkedRows, nameProblems, headingProblems };
  });
}

test.use({ viewport: { width: 1600, height: 900 } });

test.describe('FBT-048', () => {
  test('Scrolling a long ecosystem list keeps every visible row labelled with its own name.', async ({
    page,
  }) => {
    // The public scenario catalog is about 72 MB, so a slow connection spends most of the run downloading it.
    test.setTimeout(150_000);
    await narrateCatalogTest('FBT-048');
    await allowPublicFilesFromLocalApp(page.context());
    const { networkSummary, whenServicesRespond } = observeLiveReadiness(page);

    try {
      await test.step('A scenario is shown on the map', async () => {
        await openAppSignedOut(page);
        await openScenarioFinder(page);
        const viewMapButton = scenarioFinder(page).getByRole('button', {
          name: 'View map',
          exact: true,
        });
        const targetButton = (percent: number) =>
          page.locator(`#solution-finder-modal-step1-target-level-${percent}-ecosystems`);
        await whenServicesRespond(async () => {
          // The finder matches a scenario when a target changes, which only works once the catalog has arrived.
          // The required Ecosystems card is marked disabled, so its buttons need a forced click.
          await expect(async () => {
            await targetButton(30).click({ force: true });
            await targetButton(17).click({ force: true });
            await expect(viewMapButton).toBeEnabled({ timeout: 2_000 });
          }).toPass({ timeout: 90_000 });
          await viewMapButton.click();
          await expect(scenarioFinder(page)).toHaveCount(0, { timeout: 20_000 });
        });
      });

      await test.step('A large area of interest is drawn', async () => {
        await page.locator('#right-sidebar-panel-tab-aoi').click();
        const drawButton = page.locator('#aoi-dashboard-selection-control-draw-button');
        await expect(drawButton).toBeEnabled({ timeout: 30_000 });
        await drawButton.click();
        await expect(page.locator('#aoi-dashboard-selection-control-cancel-button')).toBeVisible();
        const map = (await page.locator('#map-view-container').boundingBox())!;
        const at = ([x, y]: readonly [number, number]) =>
          [map.x + x * map.width, map.y + y * map.height] as const;
        for (const corner of areaCorners) {
          await page.mouse.click(...at(corner));
          // Quicker clicks than this read as a double click, which ends the drawing early.
          await page.waitForTimeout(500);
        }
        await page.mouse.dblclick(...at(areaCorners[0]));
        await expect(page.locator('#aoi-dashboard-selection-control-clear-button')).toBeVisible();
      });

      await test.step('The ecosystem list for that area opens with more than 30 classes', async () => {
        await whenServicesRespond(async () => {
          await page.locator('#aoi-mec-open-modal-button').click({ timeout: 45_000 });
          await page.locator('#aoi-mec-modal-level-iavh').click();
          await expect(
            page.locator('#aoi-mec-modal-virtual-inner-table-body tr').first(),
          ).toBeVisible({
            timeout: 30_000,
          });
        });
        const classCount = Number(
          await page.locator('#aoi-mec-modal-level-count-iavh').innerText(),
        );
        expect(classCount, 'ecosystem classes in the drawn area').toBeGreaterThan(longListMinimum);
        await page.locator('#aoi-mec-modal-table-wrapper').scrollIntoViewIfNeeded();
      });
    } finally {
      await test.info().attach('live network summary', {
        body: JSON.stringify(networkSummary(), null, 2),
        contentType: 'application/json',
      });
    }

    const nameProblems: string[] = [];
    const headingProblems: string[] = [];
    const checkedRowsPerStep: number[] = [];
    const check = async (step: string) => {
      const reading = await readTable(page);
      checkedRowsPerStep.push(reading.checkedRows);
      nameProblems.push(...reading.nameProblems.map((problem) => `${step}: ${problem}`));
      headingProblems.push(...reading.headingProblems.map((problem) => `${step}: ${problem}`));
    };
    const wheel = async (deltaY: number, step: string) => {
      await page.mouse.wheel(0, deltaY);
      // The wheel returns before the page scrolls and the list draws its next rows.
      await page.waitForTimeout(300);
      await check(step);
    };
    const scrollTop = (selector: string) =>
      page.locator(selector).evaluate((element) => element.scrollTop);

    await test.step('Scrolling the table keeps its headings at the top', async () => {
      await check('before scrolling');
      await page.locator('#aoi-mec-modal-heading-category').hover();
      await wheel(400, 'table scrolled');
      expect(
        await scrollTop('#aoi-mec-modal-table-wrapper'),
        'the table itself scrolled',
      ).toBeGreaterThan(0);
    });

    await test.step('Scrolling down and back up the list keeps each row beside its name', async () => {
      // The list's own top is now behind the headings, so point near the bottom of the table.
      const table = (await page.locator('#aoi-mec-modal-table-wrapper').boundingBox())!;
      await page.mouse.move(table.x + table.width / 2, table.y + table.height - 60);
      for (let step = 1; step <= 12; step += 1) await wheel(wheelStepPx, `down ${step}`);
      expect(
        await scrollTop('#aoi-mec-modal-virtual-viewport'),
        'the list scrolled',
      ).toBeGreaterThan(1000);
      for (let step = 1; step <= 6; step += 1) await wheel(-wheelStepPx, `up ${step}`);
      await test.info().attach('ecosystem list after scrolling', {
        body: await page.screenshot(),
        contentType: 'image/png',
      });
    });

    expect
      .soft(nameProblems, 'rows whose name is missing, outside its row, or covered')
      .toEqual([]);
    expect
      .soft(headingProblems, 'column or group headings not visible at the top of the table')
      .toEqual([]);
    expect(
      Math.min(...checkedRowsPerStep),
      `fewest rows checked at any step (rows checked per step: ${checkedRowsPerStep.join(', ')})`,
    ).toBeGreaterThanOrEqual(3);
  });
});
