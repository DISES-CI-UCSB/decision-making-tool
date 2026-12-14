import {
  ApplicationConfig,
  inject,
  provideAppInitializer,
  provideBrowserGlobalErrorListeners,
} from '@angular/core';
import { provideHttpClient, withInterceptors } from '@angular/common/http';
import { provideRouter } from '@angular/router';
import { provideTranslateService } from '@ngx-translate/core';
import { provideTranslateHttpLoader } from '@ngx-translate/http-loader';

import { environment } from '../environments/environment';
import { routes } from './app.routes';
import { privateLayerFileInterceptor } from './core/services/private-layer-file.interceptor';
import { PrivateLayerFileService } from './core/services/private-layer-file.service';

export const appConfig: ApplicationConfig = {
  providers: [
    provideBrowserGlobalErrorListeners(),
    provideHttpClient(withInterceptors([privateLayerFileInterceptor])),
    provideAppInitializer(() => inject(PrivateLayerFileService).registerMapRequestInterceptor()),
    provideTranslateService({
      lang: environment.defaultLanguage,
      fallbackLang: 'en',
      loader: provideTranslateHttpLoader({
        prefix: '/i18n/',
        suffix: '.json',
      }),
    }),
    provideRouter(routes),
  ],
};
