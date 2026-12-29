import { signal } from '@angular/core';
import { watch, whenOnce } from '@arcgis/core/core/reactiveUtils';
import type ArcGISMap from '@arcgis/core/Map';
import type Layer from '@arcgis/core/layers/Layer';
import type ArcGISMapView from '@arcgis/core/views/MapView';

interface TrackedLayer {
  visibleHandle: { remove: () => void };
  /** Set while the map is still waiting to draw this layer. */
  abort: AbortController | null;
  drawn: boolean;
}

/**
 * Lists the visible map layers that have not been drawn yet, whichever service added them.
 *
 * A layer counts only until its first draw. Later redraws (pan, zoom, hide and show again) are ignored, so the loading
 * card does not flash. Graphics layers hold local shapes only, so they have nothing to load.
 */
export class LayerFirstDrawTracker {
  readonly pendingLayerIds = signal<readonly string[]>([]);

  private readonly tracked = new Map<Layer, TrackedLayer>();
  private view: InstanceType<typeof ArcGISMapView> | null = null;
  private layersHandle: { remove: () => void } | null = null;

  start(map: InstanceType<typeof ArcGISMap>, view: InstanceType<typeof ArcGISMapView>): void {
    this.destroy();
    this.view = view;
    this.layersHandle = map.layers.on('change', ({ added, removed }) => {
      removed.forEach((layer) => this.untrack(layer as Layer));
      added.forEach((layer) => this.track(layer as Layer));
    });
    map.layers.forEach((layer) => this.track(layer as Layer));
  }

  destroy(): void {
    this.layersHandle?.remove();
    this.layersHandle = null;
    for (const layer of [...this.tracked.keys()]) {
      this.untrack(layer);
    }
    this.view = null;
  }

  private track(layer: Layer): void {
    if (layer.type === 'graphics' || this.tracked.has(layer)) {
      return;
    }
    const entry: TrackedLayer = {
      visibleHandle: { remove: () => undefined },
      abort: null,
      drawn: false,
    };
    this.tracked.set(layer, entry);
    entry.visibleHandle = watch(
      () => layer.visible,
      () => this.sync(layer, entry),
    );
    this.sync(layer, entry);
  }

  private untrack(layer: Layer): void {
    const entry = this.tracked.get(layer);
    if (!entry) {
      return;
    }
    entry.visibleHandle.remove();
    entry.abort?.abort();
    entry.abort = null;
    this.tracked.delete(layer);
    this.publish();
  }

  private sync(layer: Layer, entry: TrackedLayer): void {
    if (entry.drawn) {
      return;
    }
    if (!layer.visible) {
      entry.abort?.abort();
      entry.abort = null;
    } else if (!entry.abort) {
      entry.abort = new AbortController();
      void this.waitForFirstDraw(layer, entry, entry.abort);
    }
    this.publish();
  }

  private async waitForFirstDraw(
    layer: Layer,
    entry: TrackedLayer,
    abort: AbortController,
  ): Promise<void> {
    try {
      const layerView = await this.view!.whenLayerView(layer);
      await whenOnce(() => !layerView.updating, abort.signal);
      if (!abort.signal.aborted) {
        entry.drawn = true;
      }
    } catch {
      // The layer failed to load, or stopped being waited for. The service that added it reports failures.
    }
    if (entry.abort === abort) {
      entry.abort = null;
      this.publish();
    }
  }

  private publish(): void {
    const pending = [...this.tracked].filter(([, entry]) => entry.abort).map(([layer]) => layer.id);
    this.pendingLayerIds.set(pending);
  }
}
