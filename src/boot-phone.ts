// Entry for the installable phone app: set up the in-page engine first, then start the interface.
import './engine/phone-setup';
import './engine/data-warning'; // Issue #109: offers back a saved record that could not be read
import './app';
