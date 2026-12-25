/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at http://mozilla.org/MPL/2.0/. */

/**
 * Shows why a form can't be sent, below the first field that needs attention.
 * (Firefox: FormValidationChild.)
 */
export class FormHintChild extends JSWindowActorChild {
  handleEvent(event) {
    switch (event.type) {
      case "MozInvalidForm":
        event.preventDefault();
        this.show(event.detail);
        break;
      case "input":
        if (this.field.validity.valid) {
          this.hide();
        } else {
          this.send();
        }
        break;
      case "blur":
      case "pagehide":
        this.hide();
        break;
    }
  }

  show(fields) {
    const custom = field => field.isFormAssociatedCustomElement;
    for (const field of fields) {
      const place = custom(field) ? field.internals.validationAnchor || field : field;
      if (field.documentGlobal !== this.contentWindow || !Services.focus.elementIsFocusable(place, 0)) {
        continue;
      }
      this.hide();
      this.field = custom(field) ? field.internals : field;
      this.place = place;
      place.focus();
      for (const type of ["input", "blur"]) {
        place.addEventListener(type, this);
      }
      this.contentWindow.addEventListener("pagehide", this, { mozSystemGroup: true });
      this.send();
      return;
    }
  }

  send() {
    const { left, top, width, height } = this.contentWindow.windowUtils.getElementBoundingScreenRect(this.place);
    this.sendAsyncMessage("Show", { text: this.field.validationMessage, left, top, width, height });
  }

  hide() {
    if (!this.place) {
      return;
    }
    for (const type of ["input", "blur"]) {
      this.place.removeEventListener(type, this);
    }
    this.contentWindow?.removeEventListener("pagehide", this, { mozSystemGroup: true });
    this.place = this.field = null;
    this.sendAsyncMessage("Hide");
  }
}
