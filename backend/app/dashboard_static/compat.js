/* Older Android WebViews: install before dashboard scripts. */
(function () {
  [Element, Document, DocumentFragment].forEach(function (type) {
    if (type.prototype.replaceChildren) return;
    Object.defineProperty(type.prototype, 'replaceChildren', {
      configurable: true, writable: true,
      value: function () {
        var doc = this.ownerDocument || this;
        var fragment = doc.createDocumentFragment();
        for (var i = 0; i < arguments.length; i++) {
          var value = arguments[i];
          fragment.appendChild(value instanceof Node ? value : doc.createTextNode(String(value)));
        }
        while (this.firstChild) this.removeChild(this.firstChild);
        this.appendChild(fragment);
      }
    });
  });
}());
