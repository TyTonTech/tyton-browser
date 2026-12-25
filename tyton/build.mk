# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at http://mozilla.org/MPL/2.0/.

# The finished program as a folder: dist/tyton
package stage-package:
	@$(MAKE) -C tyton/installer stage-package
