/* Fixed, bundled conversion script. The server never supplies executable code. */
(function () {
    function encode(v) {
        if (v === null) return 'null';
        if (typeof v === 'string') return '"' + v.replace(/\\/g, '\\\\').replace(/"/g, '\\"').replace(/\r/g, '\\r').replace(/\n/g, '\\n').replace(/\t/g, '\\t') + '"';
        if (typeof v === 'number' || typeof v === 'boolean') return String(v);
        var out = [], key;
        if (v instanceof Array) { for (key = 0; key < v.length; key++) out.push(encode(v[key])); return '[' + out.join(',') + ']'; }
        for (key in v) if (v.hasOwnProperty(key)) out.push(encode(key) + ':' + encode(v[key]));
        return '{' + out.join(',') + '}';
    }
    var input = new File(workerArgs.input), output = new File(workerArgs.output);
    var doc = null, reopened = null, oldDocument = null;
    var oldInteraction = app.userInteractionLevel;
    var pdfOptions = app.preferences.PDFFileOptions;
    var oldPage = pdfOptions.pageToOpen, oldBox = pdfOptions.pDFCropToBox;
    if (app.documents.length) oldDocument = app.activeDocument;
    function inspect(d) {
        var r = d.artboards[0].artboardRect;
        return {artboards: d.artboards.length, width_mm: Math.abs(r[2] - r[0]) * 25.4 / 72,
            height_mm: Math.abs(r[1] - r[3]) * 25.4 / 72, page_items: d.pageItems.length,
            text_frames: d.textFrames.length, linked_items: d.placedItems.length,
            color_space: d.documentColorSpace === DocumentColorSpace.CMYK ? 'CMYK' : 'RGB'};
    }
    function check(r) {
        if (r.artboards !== 1 || r.page_items < 1) throw new Error('The document must contain one non-empty artboard.');
        if (Math.abs(r.width_mm - workerArgs.width_mm) > .3 || Math.abs(r.height_mm - workerArgs.height_mm) > .3)
            throw new Error('Artboard dimensions do not match the full-bleed print PDF.');
        if (r.linked_items !== 0) throw new Error('External linked artwork is not allowed.');
        if (r.color_space !== 'CMYK') throw new Error('The print document must be CMYK.');
        if (r.text_frames !== 0) throw new Error('The source print PDF must have all text outlined.');
    }
    try {
        if (!input.exists || output.exists) throw new Error('Input is missing or output already exists.');
        app.userInteractionLevel = UserInteractionLevel.DONTDISPLAYALERTS;
        pdfOptions.pageToOpen = 1;
        pdfOptions.pDFCropToBox = PDFBoxType.PDFMEDIABOX;
        doc = app.open(input, DocumentColorSpace.CMYK);
        check(inspect(doc));
        var saveOptions = new IllustratorSaveOptions();
        saveOptions.compatibility = Compatibility.ILLUSTRATOR17;
        saveOptions.pdfCompatible = true;
        saveOptions.compressed = true;
        saveOptions.embedICCProfile = true;
        saveOptions.embedLinkedFiles = true;
        doc.saveAs(output, saveOptions);
        doc.close(SaveOptions.DONOTSAVECHANGES); doc = null;
        reopened = app.open(output);
        var result = inspect(reopened);
        check(result);
        result.reopened = true;
        result.illustrator_version = app.version;
        result.source_sha256 = workerArgs.source_sha256;
        result.method = 'native-save-reopen-from-outlined-CMYK-PDF';
        result.ok = true;
        return encode(result);
    } catch (error) {
        return encode({ok: false, error: String(error.message || error)});
    } finally {
        if (doc) try { doc.close(SaveOptions.DONOTSAVECHANGES); } catch (_) {}
        if (reopened) try { reopened.close(SaveOptions.DONOTSAVECHANGES); } catch (_) {}
        try { pdfOptions.pageToOpen = oldPage; pdfOptions.pDFCropToBox = oldBox; } catch (_) {}
        app.userInteractionLevel = oldInteraction;
        if (oldDocument) try { oldDocument.activate(); } catch (_) {}
        // Never quit Illustrator or close another user's document.
    }
}());
